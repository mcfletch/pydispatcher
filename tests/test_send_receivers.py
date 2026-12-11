"""Which receivers a send calls, in what order, and what it does to find them."""
from pydispatch import dispatcher, saferef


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
