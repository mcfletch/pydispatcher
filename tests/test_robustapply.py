from unittest import mock
from pydispatch.robustapply import *
from pydispatch import robustapply

import unittest



def noArgument():
    pass


def oneArgument(blah):
    pass


def twoArgument(blah, other):
    pass


class TestCases(unittest.TestCase):
    def test01(self):
        robustApply(noArgument)

    def test02(self):
        self.assertRaises(TypeError, robustApply, noArgument, "this")

    def test03(self):
        self.assertRaises(TypeError, robustApply, oneArgument)

    def test04(self):
        """Raise error on duplication of a particular argument"""
        self.assertRaises(TypeError, robustApply, oneArgument, "this", blah="that")

    def test_the_code_of_a_receiver_is_not_hashed(self):
        """Hashing a code object reads all of it, so a call would cost more the longer the receiver is; one with an unhashable constant has no hash."""

        def receiver(value=None):
            return value, "constant"

        code = receiver.__code__
        receiver.__code__ = code.replace(co_consts=(*code.co_consts, ["unhashable"]))
        with self.assertRaises(TypeError):
            hash(receiver.__code__)
        self.assertEqual(robustApply(receiver, value=1, other=2), (1, "constant"))

    def test_the_signature_of_a_receiver_is_derived_once(self):
        """What a receiver accepts comes from its code object, which never changes."""

        def receiver(value=None):
            return value

        with mock.patch.object(robustapply, "_signature", wraps=robustapply._signature) as derive:  # noqa: SLF001 the test counts the derivations
            for each in range(5):
                self.assertEqual(robustApply(receiver, value=each, other=2), each)
        self.assertEqual(derive.call_count, 1)

    def test_a_receiver_given_other_code_is_called_by_its_new_signature(self):
        def receiver(value=None):
            return value

        def other(other=None):
            return other

        self.assertEqual(robustApply(receiver, value=1, other=2), 1)
        receiver.__code__ = other.__code__
        self.assertEqual(robustApply(receiver, value=1, other=2), 2)

    def test_the_number_of_signatures_held_is_bounded(self):
        with mock.patch.object(robustapply, "SIGNATURE_CACHE_SIZE", 3), mock.patch.object(robustapply, "_signatures", {}) as held:
            for each in range(10):
                receiver = eval("lambda value: value + %d" % each)  # noqa: S307 a code object of its own for each
                self.assertEqual(robustApply(receiver, value=1, other=2), 1 + each)
                self.assertLessEqual(len(held), 3)

    def test_a_call_with_no_keywords_needs_no_signature_at_all(self):
        """With nothing to subset, there is nothing to look up."""
        with mock.patch.object(robustapply, "_signature") as signature:
            robustApply(twoArgument, "this", "that")
        signature.assert_not_called()

    def test_distinct_signatures_are_not_confused(self):
        """Receivers are told apart by code object, not by name or arity."""
        seen = []

        def keyworded(alpha, **rest):
            seen.append(("keyworded", alpha, rest))

        def strict(alpha):
            seen.append(("strict", alpha))

        robustApply(keyworded, alpha=1, beta=2)
        robustApply(strict, alpha=1, beta=2)
        self.assertEqual(
            seen,
            [("keyworded", 1, {"beta": 2}), ("strict", 1)],
        )

    def test_bound_methods_drop_unacceptable_keywords(self):
        """A bound method's own first argument is not counted against it."""
        class Receiver(object):
            def __init__(self):
                self.calls = []

            def handler(self, signal=None):
                self.calls.append(signal)

        target = Receiver()
        robustApply(target.handler, signal="s", sender="unwanted")
        self.assertEqual(target.calls, ["s"])

    def test_a_call_attribute_of_the_instance_is_called(self):
        """``callable()`` is False for an instance whose class has no ``__call__``."""

        class Target:
            pass

        target = Target()
        target.__call__ = lambda value: value
        self.assertEqual(robustApply(target, value=1, other=2), 1)

    def test_a_proxy_that_finds_call_through_getattr_is_called(self):
        class Target:
            def __call__(self, value):
                return value

        class Proxy:
            def __init__(self, target):
                self.target = target

            def __getattr__(self, name):
                return getattr(self.target, name)

        self.assertEqual(robustApply(Proxy(Target()), value=1, other=2), 1)


def getSuite():
    return unittest.makeSuite(TestCases, 'test')


if __name__ == "__main__":
    unittest.main()
