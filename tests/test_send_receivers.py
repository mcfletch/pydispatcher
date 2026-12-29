"""Which receivers a send calls, in what order, and what it does to find them."""
from pydispatch import dispatcher, saferef
from pydispatch.robust import sendRobust


class Listener:
    def __init__(self, heard, name):
        self.heard, self.name = heard, name

    def hear(self, signal):  # noqa: ARG002 the dispatcher names the signal the receiver is called with
        self.heard.append(self.name)


class Sender:
    pass


def test_a_send_dereferences_each_bound_method_once(monkeypatch):
    heard = []
    sender = Sender()
    listeners = [Listener(heard, 'first'), Listener(heard, 'second')]
    for each in listeners:
        dispatcher.connect(each.hear, 'once', sender)
    followed = []
    original = saferef.BoundMethodWeakref.__call__

    def follow(reference):
        followed.append(reference)
        return original(reference)

    monkeypatch.setattr(saferef.BoundMethodWeakref, '__call__', follow)
    dispatcher.send('once', sender)
    assert heard == ['first', 'second']
    assert len(followed) == 2


def test_the_receivers_of_the_sender_are_called_before_those_of_anyone():
    heard = []
    sender = Sender()
    exact, any_signal, any_sender, any_both = (
        Listener(heard, name) for name in ('exact', 'any signal', 'any sender', 'any'))
    dispatcher.connect(any_both.hear, dispatcher.Any, dispatcher.Any)
    dispatcher.connect(any_sender.hear, 'order', dispatcher.Any)
    dispatcher.connect(any_signal.hear, dispatcher.Any, sender)
    dispatcher.connect(exact.hear, 'order', sender)
    try:
        responses = dispatcher.send('order', sender)
    finally:
        dispatcher.disconnect(any_both.hear, dispatcher.Any, dispatcher.Any)
        dispatcher.disconnect(any_sender.hear, 'order', dispatcher.Any)
    assert heard == ['exact', 'any signal', 'any sender', 'any']
    assert [receiver for receiver, _response in responses] == [
        exact.hear, any_signal.hear, any_sender.hear, any_both.hear]


def test_a_receiver_connected_twice_over_is_called_once():
    heard = []
    sender = Sender()
    listener = Listener(heard, 'twice')
    dispatcher.connect(listener.hear, 'twice', sender)
    dispatcher.connect(listener.hear, dispatcher.Any, sender)
    dispatcher.send('twice', sender)
    assert heard == ['twice']


def test_a_receiver_that_is_false_is_not_called():
    class Quiet:
        def __bool__(self):
            return False

        def __call__(self, signal):  # noqa: ARG002 the dispatcher names the signal the receiver is called with
            raise AssertionError('called')

    sender = Sender()
    quiet = Quiet()
    dispatcher.connect(quiet, 'false', sender, weak=False)
    assert dispatcher.send('false', sender) == []


def test_a_receiver_connected_by_a_receiver_hears_the_same_send():
    heard = []
    sender = Sender()
    late = Listener(heard, 'late')

    class Connector:
        def hear(self, signal):  # noqa: ARG002 the dispatcher names the signal the receiver is called with
            heard.append('connector')
            dispatcher.connect(late.hear, 'grow', sender)

    connector = Connector()
    dispatcher.connect(connector.hear, 'grow', sender)
    dispatcher.send('grow', sender)
    assert heard == ['connector', 'late']


def test_a_function_and_a_strong_receiver_are_called():
    heard = []
    sender = Sender()

    def function(signal):  # noqa: ARG001 the dispatcher names the signal the receiver is called with
        heard.append('function')

    dispatcher.connect(function, 'kinds', sender)
    dispatcher.connect(lambda signal: heard.append('strong'), 'kinds', sender, weak=False)  # noqa: ARG005 the dispatcher names the signal the receiver is called with
    dispatcher.send('kinds', sender)
    assert heard == ['function', 'strong']


class Tapped:
    def __init__(self):
        self.heard = []

    def tapped(self, signal, sender):
        self.heard.append((signal, sender))


def test_a_tap_is_called_with_the_signal_and_sender_of_every_send():
    tapped, sender = Tapped(), Sender()
    dispatcher.tap(tapped.tapped)
    try:
        dispatcher.send('one', sender)
        dispatcher.send('two', sender, value=3)
        dispatcher.send('three')
    finally:
        dispatcher.untap(tapped.tapped)
    assert tapped.heard == [('one', sender), ('two', sender), ('three', dispatcher.Anonymous)]


def test_a_tap_is_called_after_the_receivers_and_is_not_among_the_responses():
    heard = []
    sender = Sender()
    listener = Listener(heard, 'receiver')

    class Late:
        def tapped(self, signal, sender):  # noqa: ARG002 a tap is called with the signal and the sender
            heard.append('tap')

    late = Late()
    dispatcher.connect(listener.hear, 'order', dispatcher.Any)
    dispatcher.tap(late.tapped)
    try:
        responses = dispatcher.send('order', sender)
    finally:
        dispatcher.untap(late.tapped)
        dispatcher.disconnect(listener.hear, 'order', dispatcher.Any)
    assert heard == ['receiver', 'tap']
    assert len(responses) == 1


def test_a_tap_that_is_let_go_is_not_called_and_is_dropped():
    tapped = Tapped()
    dispatcher.tap(tapped.tapped)
    before = len(dispatcher._taps)  # noqa: SLF001 the table of taps is what is checked
    del tapped
    dispatcher.send('after', Sender())
    assert len(dispatcher._taps) == before - 1  # noqa: SLF001 the table of taps is what is checked


def test_a_tap_made_strong_lives_until_it_is_removed():
    heard = []

    def strong(signal, sender):  # noqa: ARG001 a tap is called with the signal and the sender
        heard.append(signal)

    dispatcher.tap(strong, weak=False)
    try:
        dispatcher.send('kept', Sender())
    finally:
        dispatcher.untap(strong)
    dispatcher.send('removed', Sender())
    assert heard == ['kept']


def test_a_tap_made_twice_is_called_once():
    tapped = Tapped()
    dispatcher.tap(tapped.tapped)
    dispatcher.tap(tapped.tapped)
    try:
        dispatcher.send('twice', Sender())
    finally:
        dispatcher.untap(tapped.tapped)
    assert len(tapped.heard) == 1


def test_send_robust_calls_the_taps_after_the_receivers():
    order, sender = [], Sender()

    def receiver():
        order.append('receiver')
        return 'answer'

    def tapped(signal, sender):
        order.append((signal, sender))
        return 'not a response'

    dispatcher.connect(receiver, signal='one', sender=sender)
    dispatcher.tap(tapped)
    try:
        assert sendRobust('one', sender, payload=1) == [(receiver, 'answer')]
    finally:
        dispatcher.untap(tapped)
    assert order == ['receiver', ('one', sender)]


def test_send_robust_logs_the_error_of_a_tap_and_calls_the_others(caplog):
    tapped, sender = Tapped(), Sender()

    def failing(signal, sender):  # noqa: ARG001 a tap is called with the signal and the sender
        raise ValueError('a tap that fails')

    dispatcher.tap(failing)
    dispatcher.tap(tapped.tapped)
    try:
        assert sendRobust('one', sender) == []
    finally:
        dispatcher.untap(failing)
        dispatcher.untap(tapped.tapped)
    assert tapped.heard == [('one', sender)]
    [record] = caplog.records
    assert record.exc_info[0] is ValueError


def test_send_exact_calls_no_tap():
    tapped, sender = Tapped(), Sender()
    dispatcher.tap(tapped.tapped)
    try:
        dispatcher.sendExact('one', sender)
    finally:
        dispatcher.untap(tapped.tapped)
    assert tapped.heard == []
