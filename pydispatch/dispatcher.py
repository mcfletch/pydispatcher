"""Multiple-producer-multiple-consumer signal-dispatching

dispatcher is the core of the PyDispatcher system,
providing the primary API and the core logic for the
system.

Module attributes of note:

    Any -- Singleton used to signal either "Any Sender" or
        "Any Signal".  See documentation of the _Any class.
    Anonymous -- Singleton used to signal "Anonymous Sender"
        See documentation of the _Anonymous class.

Internal attributes:
    WEAKREF_TYPES -- tuple of types/classes which represent
        weak references to receivers, and thus must be de-
        referenced on retrieval to retrieve the callable
        object
    connections -- { senderkey (id) : { signal : [receivers...]}}
    senders -- { senderkey (id) : weakref(sender) }
        used for cleaning up sender references on sender
        deletion
    sendersBack -- { receiverkey (id) : [senderkey (id)...] }
        used for cleaning up receiver references on receiver
        deletion, (considerably speeds up the cleanup process
        vs. the original code.)
"""
import weakref
from collections.abc import Callable, Iterator
# `Any` is this module's own public singleton -- the "any sender" marker --
# so typing's is aliased rather than imported under its own name.
from typing import Any as AnyType, Optional

from pydispatch import saferef, robustapply, errors

class _Parameter:
    """Used to represent default parameter values."""
    def __repr__(self) -> str:
        return self.__class__.__name__

class _Any(_Parameter):
    """Singleton used to signal either "Any Sender" or "Any Signal"

    The Any object can be used with connect, disconnect,
    send, or sendExact to signal that the parameter given
    Any should react to all senders/signals, not just
    a particular sender/signal.
    """
Any = _Any()

class _Anonymous(_Parameter):
    """Singleton used to signal "Anonymous Sender"

    The Anonymous object is used to signal that the sender
    of a message is not specified (as distinct from being
    "any sender").  Registering callbacks for Anonymous
    will only receive messages sent without senders.  Sending
    with anonymous will only send messages to those receivers
    registered for Any or Anonymous.

    Note:
        The default sender for connect is Any, while the
        default sender for send is Anonymous.  This has
        the effect that if you do not specify any senders
        in either function then all messages are routed
        as though there was a single sender (Anonymous)
        being used everywhere.
    """
Anonymous = _Anonymous()

WEAKREF_TYPES = (weakref.ReferenceType, saferef.BoundMethodWeakref)

# The shapes this module's own docstring gives, said where a checker reads
# them. `senderkey` and `receiverkey` are `id()` values, so `int`; a signal is
# whatever a caller connects with, and a receiver is any callable or a weak
# reference standing in for one.
connections: dict[int, dict[AnyType, list[AnyType]]] = {}
senders: dict[int, AnyType] = {}
sendersBack: dict[int, list[int]] = {}
# { senderkey : { signal : set(receiver) } } -- an O(1) presence mirror of
# the connections receiver lists. connect() consults it to skip the O(len)
# dedup scan in _removeOldBackRefs when a receiver is not yet registered for a
# (senderkey, signal), so that wiring N receivers to one shared sender is O(N).
# It holds what the lists hold and compares as they do, by equality: each
# weakref.ref(function, callback) is a new object, equal to the one before.
# A stale "present" entry costs one scan, and every append records itself here.
_receiverIndex: dict[int, dict[AnyType, set[AnyType]]] = {}


def _indexContains(senderkey: AnyType, signal: AnyType, receiver: AnyType) -> bool:
    """Whether receiver may be registered; True for one that cannot be hashed, which the index does not hold"""
    try:
        hash(receiver)
    except TypeError:
        return True
    return receiver in _receiverIndex.get(senderkey, {}).get(signal, ())


def _indexAdd(senderkey: AnyType, signal: AnyType, receiver: AnyType) -> None:
    try:
        _receiverIndex.setdefault(senderkey, {}).setdefault(signal, set()).add(receiver)
    except (TypeError, AttributeError):
        pass


def _indexDiscard(senderkey: AnyType, signal: AnyType, receiver: AnyType) -> None:
    try:
        bysignal = _receiverIndex[senderkey]
        found = bysignal[signal]
        found.discard(receiver)
    except (KeyError, TypeError):
        return
    if not found:
        bysignal.pop(signal, None)
        if not bysignal:
            _receiverIndex.pop(senderkey, None)


def _indexDropSender(senderkey: AnyType) -> None:
    try:
        _receiverIndex.pop(senderkey, None)
    except (TypeError, AttributeError):
        pass


def connect(receiver: AnyType, signal: AnyType = Any, sender: AnyType = Any,
            weak: bool = True) -> None:
    """Connect receiver to sender for signal

    receiver -- a callable Python object which is to receive
        messages/signals/events.  Receivers must be hashable
        objects.

        if weak is True, then receiver must be weak-referencable
        (more precisely saferef.safeRef() must be able to create
        a reference to the receiver).

        Receivers are fairly flexible in their specification,
        as the machinery in the robustApply module takes care
        of most of the details regarding figuring out appropriate
        subsets of the sent arguments to apply to a given
        receiver.

        Note:
            if receiver is itself a weak reference (a callable),
            it will be de-referenced by the system's machinery,
            so *generally* weak references are not suitable as
            receivers, though some use might be found for the
            facility whereby a higher-level library passes in
            pre-weakrefed receiver references.

    signal -- the signal to which the receiver should respond

        if Any, receiver will receive any signal from the
        indicated sender (which might also be Any, but is not
        necessarily Any).

        Otherwise must be a hashable Python object other than
        None (DispatcherError raised on None).

    sender -- the sender to which the receiver should respond

        if Any, receiver will receive the indicated signals
        from any sender.

        if Anonymous, receiver will only receive indicated
        signals from send/sendExact which do not specify a
        sender, or specify Anonymous explicitly as the sender.

        Otherwise can be any python object.

    weak -- whether to use weak references to the receiver
        By default, the module will attempt to use weak
        references to the receiver objects.  If this parameter
        is false, then strong references will be used.

    returns None, may raise DispatcherTypeError
    """
    if signal is None:
        raise errors.DispatcherTypeError(
            'Signal cannot be None (receiver=%r sender=%r)'%( receiver,sender)
        )
    if weak:
        receiver = saferef.safeRef(receiver, onDelete=_removeReceiver)
    senderkey = id(sender)
    if senderkey in connections:
        signals = connections[senderkey]
    else:
        connections[senderkey] = signals = {}
    # Keep track of senders for cleanup.
    # Is Anonymous something we want to clean up?
    if sender not in (None, Anonymous, Any):
        def remove(_ref: AnyType, senderkey: AnyType = senderkey) -> None:
            _removeSender(senderkey=senderkey)
        # A sender that cannot be weakly referenced (a str, an int, a tuple)
        # is not recorded here, so its connections stay until disconnected.
        try:
            weakSender = weakref.ref(sender, remove)
        except TypeError:
            pass
        else:
            senders[senderkey] = weakSender

    receiverID = id(receiver)
    # get current set, remove any current references to
    # this receiver in the set, including back-references
    if signal in signals:
        receivers = signals[signal]
        # The dedup scan is only meaningful when this receiver might
        # already be registered here; the presence index answers that in O(1),
        # turning an O(N^2) shared-sender wire-up into O(N).
        if _indexContains(senderkey, signal, receiver):
            _removeOldBackRefs(senderkey, signal, receiver, receivers)
    else:
        receivers = signals[signal] = []
    current = sendersBack.get( receiverID )
    if current is None:
        sendersBack[ receiverID ] = current = []
    if senderkey not in current:
        current.append(senderkey)

    receivers.append(receiver)
    _indexAdd(senderkey, signal, receiver)



def disconnect(receiver: AnyType, signal: AnyType = Any, sender: AnyType = Any,
               weak: bool = True) -> None:
    """Disconnect receiver from sender for signal

    receiver -- the registered receiver to disconnect
    signal -- the registered signal to disconnect
    sender -- the registered sender to disconnect
    weak -- the weakref state to disconnect

    disconnect reverses the process of connect,
    the semantics for the individual elements are
    logically equivalent to a tuple of
    (receiver, signal, sender, weak) used as a key
    to be deleted from the internal routing tables.
    (The actual process is slightly more complex
    but the semantics are basically the same).

    Note:
        Using disconnect is not required to cleanup
        routing when an object is deleted, the framework
        will remove routes for deleted objects
        automatically.  It's only necessary to disconnect
        if you want to stop routing to a live object.

    returns None, may raise DispatcherTypeError or
        DispatcherKeyError
    """
    if signal is None:
        raise errors.DispatcherTypeError(
            'Signal cannot be None (receiver=%r sender=%r)'%( receiver,sender)
        )
    if weak:
        receiver = saferef.safeRef(receiver)
    senderkey = id(sender)
    try:
        signals = connections[senderkey]
        receivers = signals[signal]
    except KeyError as err:
        # `from err`: the lookup that failed is what this reports, so the
        # traceback should show it rather than read as an error raised while
        # handling one.
        raise errors.DispatcherKeyError(
            """No receivers found for signal %r from sender %r""" %(
                signal,
                sender
            )
        ) from err
    try:
        # also removes from receivers
        _removeOldBackRefs(senderkey, signal, receiver, receivers)
    except ValueError as err:
        raise errors.DispatcherKeyError(
            """No connection to receiver %s for signal %s from sender %s""" %(
                receiver,
                signal,
                sender
            )
        ) from err
    _cleanupConnections(senderkey, signal)

def getReceivers( sender: AnyType = Any, signal: AnyType = Any ) -> list[AnyType]:
    """Get list of receivers from global tables

    This utility function allows you to retrieve the
    raw list of receivers from the connections table
    for the given sender and signal pair.

    Note:
        there is no guarantee that this is the actual list
        stored in the connections table, so the value
        should be treated as a simple iterable/truth value
        rather than, for instance a list to which you
        might append new records.

    Normally you would use liveReceivers( getReceivers( ...))
    to retrieve the actual receiver objects as an iterable
    object.
    """
    # Asked four times for each send, and mostly of a pair nothing is connected
    # to: a test costs less than raising and catching a KeyError.
    signals = connections.get(id(sender))
    if signals is None:
        return []
    return signals.get(signal) or []

def liveReceivers(receivers: AnyType) -> Iterator[AnyType]:
    """Filter sequence of receivers to get resolved, live receivers

    This is a generator which will iterate over
    the passed sequence, checking for weak references
    and resolving them, then returning all live
    receivers.
    """
    for receiver in receivers:
        if isinstance( receiver, WEAKREF_TYPES):
            # Dereference the weak reference.
            receiver = receiver()
            if receiver is not None:
                yield receiver
        else:
            yield receiver



def _receiverLists(sender: AnyType, signal: AnyType) -> tuple[AnyType, ...]:
    """The four lists of the connections table a signal from sender goes to,
    each None or the table's own list"""
    own = connections.get(id(sender))
    anyone = connections.get(id(Any))
    return (
        # Receivers of *this* signal from *this* sender,
        own.get(signal) if own else None,
        # of *any* signal from *this* sender,
        own.get(Any) if own else None,
        # of *this* signal from *any* sender,
        anyone.get(signal) if anyone else None,
        # and of *any* signal from *any* sender.
        anyone.get(Any) if anyone else None,
    )

def getAllReceivers( sender: AnyType = Any, signal: AnyType = Any ) -> Iterator[AnyType]:
    """Get list of all receivers from global tables

    This gets all receivers which should receive
    the given signal from sender, each receiver should
    be produced only once by the resulting generator
    """
    receivers = {}
    for found in _receiverLists(sender, signal):
        for receiver in found or ():
            if receiver: # filter out dead instance-method weakrefs
                try:
                    if receiver not in receivers:
                        receivers[receiver] = 1
                        yield receiver
                except TypeError:
                    # dead weakrefs raise TypeError on hash...
                    pass

def send(signal: AnyType = Any, sender: AnyType = Anonymous, *arguments: AnyType,
         **named: AnyType) -> list[AnyType]:
    """Send signal from sender to all connected receivers.

    signal -- (hashable) signal value, see connect for details

    sender -- the sender of the signal

        if Any, only receivers registered for Any will receive
        the message.

        if Anonymous, only receivers registered to receive
        messages from Anonymous or Any will receive the message

        Otherwise can be any python object (normally one
        registered with a connect if you actually want
        something to occur).

    arguments -- positional arguments which will be passed to
        *all* receivers. Note that this may raise TypeErrors
        if the receivers do not allow the particular arguments.
        Note also that arguments are applied before named
        arguments, so they should be used with care.

    named -- named arguments which will be filtered according
        to the parameters of the receivers to only provide those
        acceptable to the receiver.

    Return a list of tuple pairs [(receiver, response), ... ]

    if any receiver raises an error, the error propagates back
    through send, terminating the dispatch loop, so it is quite
    possible to not have all receivers called if a raises an
    error.
    """
    # The receivers are those of liveReceivers(getAllReceivers(sender, signal)),
    # found in one loop that follows each weak reference once.
    everything = {'signal': signal, 'sender': sender, **named}
    responses: list[AnyType] = []
    called: set[AnyType] = set()
    apply = robustapply.robustApply
    for found in _receiverLists(sender, signal):
        for reference in found or ():
            if isinstance(reference, WEAKREF_TYPES):
                receiver = reference()
                if receiver is None:
                    continue
            elif reference:
                receiver = reference
            else:
                continue
            try:
                if reference in called:
                    continue
                called.add(reference)
            except TypeError:
                # A receiver that cannot be hashed is not called.
                continue
            responses.append((receiver, apply(receiver, *arguments, **everything)))
    if _taps:
        _tapped(signal, sender)
    return responses


#: References to the receivers of :func:`tap`, each called to give the receiver or None where it has gone.
_taps: list[AnyType] = []


def _strong(receiver: AnyType) -> AnyType:
    """A reference that answers ``receiver`` for as long as it is held."""
    return lambda: receiver


def tap(receiver: AnyType, weak: bool = True) -> None:
    """Call ``receiver(signal, sender)`` for every signal sent with :func:`send` or :func:`~pydispatch.robust.sendRobust`,
    after the receivers connected to it.

    :func:`sendExact` calls no tap, as it calls no receiver connected to ``Any``.

    A tap is for a receiver of every signal of every sender that needs nothing else of the send: it is called with the signal and the
    sender and with none of the named arguments, and what it returns is not in the responses.  It is called
    without the argument matching of :func:`~pydispatch.robustapply.robustApply`, which a receiver connected to ``Any`` and ``Any`` pays for
    on each signal.

    weak -- whether to hold the receiver by a weak reference, as :func:`connect` does; a tap whose receiver has gone is dropped by the next send.
    """
    if any(each() == receiver for each in _taps):
        return
    _taps.append(saferef.safeRef(receiver) if weak else _strong(receiver))


def untap(receiver: AnyType) -> None:
    """Stop calling ``receiver``, which :func:`tap` was given; one that was not given is ignored."""
    _taps[:] = [each for each in _taps if each() not in (None, receiver)]


def _tapped(signal: AnyType, sender: AnyType, failed: Optional[Callable[[AnyType], None]] = None) -> None:
    """Call the taps with ``signal`` and ``sender``, and drop those whose receivers have gone.

    failed -- called with the receiver, while its exception is handled, for each tap that raises an Exception, after which the
        rest are called; without it the exception propagates.
    """
    gone = False
    for reference in tuple(_taps):
        receiver = reference()
        if receiver is None:
            gone = True
            continue
        try:
            receiver(signal, sender)
        except Exception:
            if failed is None:
                raise
            failed(receiver)
    if gone:
        _taps[:] = [each for each in _taps if each() is not None]


def sendExact( signal: AnyType = Any, sender: AnyType = Anonymous, *arguments: AnyType,
               **named: AnyType ) -> list[AnyType]:
    """Send signal only to those receivers registered for exact message

    sendExact allows for avoiding Any/Anonymous registered
    handlers, sending only to those receivers explicitly
    registered for a particular signal on a particular
    sender.
    """
    responses = []
    for receiver in liveReceivers(getReceivers(sender, signal)):
        response = robustapply.robustApply(
            receiver,
            *arguments,
            signal=signal,
            sender=sender,
            **named
        )
        responses.append((receiver, response))
    return responses


def _removeReceiver(receiver: AnyType) -> None:
    """Remove receiver from connections.

    Answers nothing: this is what a safe reference calls as it dies, and
    ``safeRef`` neither reads the answer nor has anyone to hand it to.
    """
    if not sendersBack:
        # During module cleanup the mapping will be replaced with None
        return
    backKey = id(receiver)
    try:
        backSet = sendersBack.pop(backKey)
    except KeyError:
        return
    else:
        for senderkey in backSet:
            try:
                signals = list(connections[senderkey].keys())
            except KeyError:
                pass
            else:
                for signal in signals:
                    try:
                        receivers = connections[senderkey][signal]
                    except KeyError:
                        pass
                    else:
                        try:
                            receivers.remove( receiver )
                        except ValueError:
                            pass
                        _indexDiscard(senderkey, signal, receiver)
                    _cleanupConnections(senderkey, signal)

def _cleanupConnections(senderkey: AnyType, signal: AnyType) -> None:
    """Delete any empty signals for senderkey. Delete senderkey if empty."""
    try:
        receivers = connections[senderkey][signal]
    except KeyError:
        pass
    else:
        if not receivers:
            # No more connected receivers. Therefore, remove the signal.
            try:
                signals = connections[senderkey]
            except KeyError:
                pass
            else:
                del signals[signal]
                if not signals:
                    # No more signal connections. Therefore, remove the sender.
                    _removeSender(senderkey)

def _removeSender(senderkey: AnyType) -> None:
    """Remove senderkey from connections."""
    _removeBackrefs(senderkey)
    _indexDropSender(senderkey)
    try:
        del connections[senderkey]
    except KeyError:
        pass
    # Senderkey will only be in senders dictionary if sender
    # could be weakly referenced.
    try:
        del senders[senderkey]
    except KeyError:
        pass


def _removeBackrefs( senderkey: AnyType ) -> None:
    """Remove all back-references to this senderkey"""
    signals = connections.get( senderkey )
    if signals is None:
        return
    items = list(signals.items())
    def allReceivers( ) -> Iterator[AnyType]:
        for _signal,set in items:
            for item in set:
                yield item
    for receiver in allReceivers():
        _killBackref( receiver, senderkey )

def _removeOldBackRefs(senderkey: AnyType, signal: AnyType, receiver: AnyType,
                       receivers: AnyType) -> bool:
    """Kill old sendersBack references from receiver

    This guards against multiple registration of the same
    receiver for a given signal and sender leaking memory
    as old back reference records build up.

    Also removes old receiver instance from receivers
    """
    try:
        index = receivers.index(receiver)
        # need to scan back references here and remove senderkey
    except ValueError:
        return False
    else:
        oldReceiver = receivers[index]
        del receivers[index]
        _indexDiscard(senderkey, signal, oldReceiver)
        found = 0
        signals = connections.get(signal)
        if signals is not None:
            for sig,recs in connections.get(signal,{}).items():
                if sig != signal:
                    for rec in recs:
                        if rec is oldReceiver:
                            found = 1
                            break
        if not found:
            _killBackref( oldReceiver, senderkey )
            return True
        return False


def _killBackref( receiver: AnyType, senderkey: AnyType ) -> bool:
    """Do the actual removal of back reference from receiver to senderkey"""
    receiverkey = id(receiver)
    set = sendersBack.get( receiverkey )
    if set is None:
        return True
    while senderkey in set:
        try:
            set.remove( senderkey )
        except ValueError:
            break
    if not set:
        try:
            del sendersBack[ receiverkey ]
        except KeyError:
            pass
    return True
