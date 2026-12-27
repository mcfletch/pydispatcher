from pydispatch.robustapply import *
from pydispatch import robustapply

import unittest


class TestCases(unittest.TestCase):
    def test_keyword_only(self):
        """Test that we can handle a keyword-only argument via robustapply where there are *no* variadic args"""

        def foo(a, b, /, c, d, *, e):
            pass

        robustApply(foo, 1, 2, 3, 4, e=6)

    def test_keyword_only_after_args(self):
        """Test that we can handle a keyword-only argument via robustapply where there are *no* variadic args"""
        moos = []

        def foo(a, b, /, c, d, *m, e):
            moos.append((a, b, c, d, m, e))

        robustApply(foo, 1, 2, 3, 4, 8, e=6)
        assert moos == [(1, 2, 3, 4, (8,), 6)], moos

    def test_positional_only(self):
        """Test that positional-only errors are properly raised"""

        def foo(a, b, /, c, d, *, e):
            pass

        self.assertRaises(TypeError, robustApply, foo, a=0, b=3, c=4, d=5, e=8)

    def test_optional_positional_only(self):
        """Omitted positional-only defaults must not hide valid keywords."""

        def receiver(a=1, /, b=2, c=3, *, d=4):
            return a, b, c, d

        self.assertEqual(
            robustApply(receiver, b=20, c=30, d=40, unrelated=True),
            (1, 20, 30, 40),
        )
        self.assertEqual(
            robustApply(receiver, 10, b=20, c=30, d=40),
            (10, 20, 30, 40),
        )

    def test_optional_positional_only_bound_method(self):
        """The implicit receiver occupies a positional slot of its own."""

        class Receiver:
            def handler(self, a=1, /, b=2, c=3, d=4):
                return a, b, c, d

        target = Receiver()
        self.assertEqual(
            robustApply(target.handler, b=20, c=30, d=40, unrelated=True),
            (1, 20, 30, 40),
        )
        self.assertEqual(
            robustApply(target.handler, 10, b=20, c=30, d=40),
            (10, 20, 30, 40),
        )

    def test_bound_receiver_name_is_not_a_keyword_parameter(self):
        """Extra keywords cannot bind the object of an already-bound method."""

        class Receiver:
            def handler(self, value=1, *, signal=2):
                return value, signal

        target = Receiver()
        self.assertEqual(
            robustApply(target.handler, 10, self=object(), signal=20),
            (10, 20),
        )
        with self.assertRaises(TypeError):
            robustApply(target.handler, 10, value=20)

    def test_supplied_positional_only_name_as_keyword(self):
        """A keyword cannot conflict with a positional-only parameter."""

        def plain(sender, /):
            return sender

        class Receiver:
            def method(self, sender, /):
                return sender

        for receiver in (plain, Receiver().method):
            self.assertEqual(robustApply(receiver, 1, sender=2), 1)

    def test_supplied_positional_only_name_reaches_var_keywords(self):
        """With ``**kwargs``, the keyword is passed through, as in Python."""

        def plain(sender, /, **kwargs):
            return sender, kwargs

        class Receiver:
            def method(self, sender, /, **kwargs):
                return sender, kwargs

        for receiver in (plain, Receiver().method):
            self.assertEqual(
                robustApply(receiver, 1, sender=2), (1, {'sender': 2})
            )

    def test_prevent_passing_varargs(self):
        """Verify that passing varargs parameter name will not cause TypeError"""

        def foo(a, *moo, e):
            pass

        robustApply(foo, a=0, moo=(1, 2, 3), e=8)

    def test_prevent_passing_varnamed(self):
        """Verify that passing varnamed parameter name will not cause TypeError"""

        def foo(a, e, **moo):
            pass

        robustApply(foo, a=0, moo=(1, 2, 3), e=8)

    def test_argument_counts(self):
        """Sanity check for argcount with both varargs and named-only"""

        def foo(a, b, /, c, d, *m, e, **v):
            pass

        rec, co, startIndex = robustapply.function(foo)
        assert startIndex == 0, startIndex  # should be 0 for function
        assert rec is foo
        assert co
        assert co.co_argcount == 4, co.co_argcount
        assert co.co_varnames == ('a', 'b', 'c', 'd', 'e', 'm', 'v'), co.co_varnames
