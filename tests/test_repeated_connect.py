"""Connecting a receiver again replaces its connection, whatever kind of receiver it is."""
import pytest

from pydispatch import dispatcher, robustapply, saferef


class Sender:
    pass


class Listener:
    def __init__(self):
        self.heard = 0

    def hear(self):
        self.heard += 1


class Unhashable:
    __hash__ = None

    def __eq__(self, other):
        return self is other

    def __call__(self):
        pass


def function():
    pass


listener, unhashable = Listener(), Unhashable()


@pytest.mark.parametrize('weak', [True, False])
@pytest.mark.parametrize('receiver', [lambda: function, lambda: listener.hear, lambda: unhashable], ids=['function', 'method', 'unhashable'])
def test_a_receiver_connected_twice_is_registered_once_and_one_disconnect_removes_it(receiver, weak):
    sender = Sender()
    for _ in range(2):
        # A bound method is a new object each time it is looked up.
        dispatcher.connect(receiver(), 'again', sender, weak=weak)
    assert len(dispatcher.getReceivers(sender, 'again')) == 1
    dispatcher.disconnect(receiver(), 'again', sender, weak=weak)
    assert dispatcher.getReceivers(sender, 'again') == []


def test_an_unhashable_receiver_is_registered_once_after_another_has_gone():
    sender, receiver = Sender(), Unhashable()
    dispatcher.connect(receiver, 'again', sender)
    dispatcher.connect(function, 'again', sender)
    dispatcher.disconnect(function, 'again', sender)
    dispatcher.connect(receiver, 'again', sender)
    assert len(dispatcher.getReceivers(sender, 'again')) == 1


def test_a_receiver_connected_again_is_called_last():
    order, sender = [], Sender()

    def first():
        order.append('first')

    def second():
        order.append('second')

    for each in (first, second, first):
        dispatcher.connect(each, 'order', sender)
    dispatcher.send('order', sender)
    assert order == ['second', 'first']


def test_a_method_connected_to_many_senders_has_one_deletion_callback():
    listener, senders = Listener(), [Sender() for _ in range(50)]
    for sender in senders:
        dispatcher.connect(listener.hear, 'many', sender)
    assert len(saferef.safeRef(listener.hear).deletionMethods) == 1


@pytest.mark.parametrize('module', [saferef, robustapply])
def test_a_star_import_does_not_replace_the_any_sender(module):
    assert not hasattr(module, 'Any')
