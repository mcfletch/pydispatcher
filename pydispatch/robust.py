"""Module implementing error-catching version of send (sendRobust)"""
import logging
from typing import Any as AnyType

from pydispatch import dispatcher
from pydispatch.dispatcher import Any, Anonymous, liveReceivers, getAllReceivers
from pydispatch.robustapply import robustApply

log = logging.getLogger(__name__)


def _tap_failed(receiver: AnyType) -> None:
    log.exception('A tap raised an error: %r', receiver)


def sendRobust(
    signal: AnyType = Any,
    sender: AnyType = Anonymous,
    *arguments: AnyType, **named: AnyType
) -> list[AnyType]:
    """Send signal from sender to all connected receivers catching errors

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

    if any receiver raises an error (specifically any subclass of Exception),
    the error instance is returned as the result for that receiver.

    Taps (see dispatcher.tap) are called after the receivers. The error of a
    tap is logged, as a tap has no entry in the responses.
    """
    # Call each receiver with whatever arguments it can accept.
    # Return a list of tuple pairs [(receiver, response), ... ].
    responses = []
    for receiver in liveReceivers(getAllReceivers(sender, signal)):
        try:
            response = robustApply(
                receiver,
                *arguments,
                signal=signal,
                sender=sender,
                **named
            )
        except Exception as err:  # noqa: BLE001 sendRobust answers each receiver's error as its response
            responses.append((receiver, err))
        else:
            responses.append((receiver, response))
    if dispatcher._taps:  # noqa: SLF001 the table of the package's own dispatcher
        dispatcher._tapped(signal, sender, _tap_failed)  # noqa: SLF001 the table of the package's own dispatcher
    return responses
