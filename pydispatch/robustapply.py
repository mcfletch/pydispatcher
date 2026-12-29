"""Robust apply mechanism

Provides a function "call", which can sort out
what arguments a given callable object can take,
and subset the given arguments to match only
those which are acceptable.
"""
import sys
from types import CodeType, FunctionType, MethodType
from typing import Any as AnyType, Callable

if sys.hexversion >= 0x3000000:
    im_func = '__func__'
    im_self = '__self__'
    im_code = '__code__'
    func_code = '__code__'
else:
    im_func = 'im_func'
    im_self = 'im_self'
    im_code = 'im_code'
    func_code = 'func_code'


def function(receiver: AnyType) -> tuple[Callable[..., AnyType], CodeType, int]:
    """Get function-like callable object for given receiver

    returns (function_or_method, codeObject, fromMethod)

    If fromMethod is true, then the callable already
    has its first argument bound
    """
    # The two shapes almost every receiver has, each settled by a single check
    # rather than by the attribute walk below. Neither is redirected by it: a
    # bound method's and a function's __call__ is a method-wrapper, carrying
    # neither im_func nor im_code, so this is the same answer arrived at sooner.
    if isinstance(receiver, MethodType):
        return receiver, receiver.__func__.__code__, 1
    if isinstance(receiver, FunctionType):
        return receiver, receiver.__code__, 0
    # Not callable(), which asks the type: a proxy finds __call__ through
    # __getattr__, and an instance may have one of its own.
    if hasattr(receiver, '__call__'):  # noqa: B004 the attribute is what is called
        # Reassign receiver to the actual method that will be called.
        if hasattr(receiver.__call__, im_func) or hasattr(receiver.__call__, im_code):
            receiver = receiver.__call__
    if hasattr(receiver, im_func):
        # an instance-method...
        return receiver, getattr(getattr(receiver, im_func), func_code), 1
    elif not hasattr(receiver, func_code):
        raise ValueError('unknown reciever type %s %s' % (receiver, type(receiver)))
    return receiver, getattr(receiver, func_code), 0


VAR_ARGS = 4
VAR_NAMES = 8

#: How many receivers' signatures are remembered; all are let go when there are
#: more, so that a process which compiles code as it runs does not keep it all.
SIGNATURE_CACHE_SIZE = 4096
# { id(code object) : (code object, its _signature) }. Hashing a code object
# reads all of it, so it is found by id(), at a cost that does not depend on the
# length of the receiver. The entry holds the code object, so no other has its id.
_signatures: dict[int, tuple[CodeType, tuple[bool, int, tuple[str, ...],
                                             tuple[str, ...]]]] = {}


def _signature(codeObject: CodeType) -> tuple[bool, int, tuple[str, ...],
                                             tuple[str, ...]]:
    """What robustApply needs to know about a receiver's parameters

    Returns ``(has_varnames, posonly_count, posnamed_arguments,
    named_onlyarguments)``.

    ``co_varnames`` lists the parameters first -- positional-or-keyword
    (``co_argcount`` of them) then keyword-only (``co_kwonlyargcount``) --
    followed by any ``*args``/``**kwargs`` slot and then the function's ordinary
    local variables. The acceptable keyword names are exactly the keyword-only
    parameters; bounding by ``co_kwonlyargcount`` so a local that merely shares
    a caller's argument name (a receiver with an internal ``value``, say) is not
    mistaken for one.
    """
    argcount = codeObject.co_argcount
    posonly_count = getattr(codeObject, 'co_posonlyargcount', 0)
    kwonly_count = getattr(codeObject, 'co_kwonlyargcount', 0)
    return (
        bool(codeObject.co_flags & VAR_NAMES),
        posonly_count,
        codeObject.co_varnames[posonly_count:argcount],
        codeObject.co_varnames[argcount : argcount + kwonly_count],
    )


def robustApply(receiver: AnyType, *arguments: AnyType, **named: AnyType) -> AnyType:
    """Call receiver with arguments and an appropriate subset of named

    The effect of this wrapper is to allow for specifying a large number
    of parameters which may not exist in the final function via named
    parameters, and have those parameters ignored in the final call.
    """
    receiver, codeObject, startIndex = function(receiver)
    if named:
        known = _signatures.get(id(codeObject))
        if known is None:
            if len(_signatures) >= SIGNATURE_CACHE_SIZE:
                _signatures.clear()
            known = _signatures[id(codeObject)] = (codeObject, _signature(codeObject))
        (
            has_varnames,
            posonly_count,
            posnamed_arguments,
            named_onlyarguments,
        ) = known[1]

        # How many of the keyword-capable parameters the bound object and
        # ``arguments`` fill. Positional-only parameters come first and have no
        # keyword name, so they are counted off.
        filled = startIndex + len(arguments) - posonly_count

        # Implements: You can't have a parameter in both args and keywords, reporting an easily debugged message
        if filled > 0:
            # The bound object's own parameter is skipped, unless it is
            # positional-only and so already counted off.
            for name in posnamed_arguments[0 if posonly_count else startIndex:filled]:
                if name in named:
                    raise TypeError(
                        """Argument %r specified both positionally and as a keyword for calling %r"""
                        % (
                            name,
                            receiver,
                        )
                    )
        else:
            filled = 0
        # Implements: You can only passed keyword parameters if the parameter exists and is not a
        # positional-only parameter or a varargs or varkeywords paramter. Note that this silently
        # drops TypeErrors for passing the name of the varargs or varkeyword variables because it
        # only allows through the valid arg-names for the function
        if not has_varnames:
            acceptable = (
                posnamed_arguments[filled:] + named_onlyarguments
            )
            # fc does not have a **kwds type parameter, therefore
            # remove unacceptable arguments.
            named = {k: v for k, v in named.items() if k in acceptable}
    return receiver(*arguments, **named)
