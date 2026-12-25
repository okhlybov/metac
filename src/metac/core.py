import re
import sys
import textwrap
import functools
import types
import typing
import inspect
import weakref
from metac.module import Entity, Code, SystemHeader
from collections.abc import Iterable # substitute for missing iterable()


_type_rxcache = [] # [ (rx, type) ]
_type_cache = {} # { name: type }
_composite_cache = weakref.WeakValueDictionary() # { name: Composite }


def _type2type(obj):
  return obj if isinstance(obj, Type) else None


def _str2type(obj):
  if isinstance(obj, str):
    for rx, type in _type_rxcache:
      if rx.match(obj):
        _type_cache[type.name] = type
        return type
    if obj in _type_cache:
      return _type_cache[obj]
    if obj in _composite_cache:
      return _composite_cache[obj]
    return Primitive(obj)
  return None


#
def _type(obj):
  for c in (_type2type, _str2type):
    if x := c(obj):
      return x
  if isinstance(obj, Template):
    raise TraitError(
      f"{obj!r} is an unmaterialized parametrization - the C type it describes "
      f"needs a name: call it with one ({obj._cls.__name__}[...]<name>), directly "
      f"or inside the enclosing subscript")
  raise TypeError(f"{obj} is not convertible to Type")


#
def _value(obj):
  match obj:
    # TODO complex
    case Value(): return obj
    case int(): return Literal("int", obj)
    case float(): return Literal("double", obj)
    # A raw string is the escape hatch for hand-written expressions: the contents
    # are emitted verbatim and the declared type is never consulted, so the author
    # takes full responsibility for matching the expected indirection (&-addressing
    # included) - this is intentional, do not type-check it against the target
    case str(): return Literal("int", obj)
  raise TypeError(f"{obj} is not convertible to Value")


#
def _parameter(obj):
  match obj:
    case Callable.Parameter(): return obj
    case _: return Callable.In(obj)


#
def _result(obj):
  match obj:
    case Callable.Parameter(): return obj
    case _: return Callable.Result(_type(obj)) # The result is a value owned by the caller - pairs with the view_type used for borrowing


#
_intersection_cache = {}


class _IntersectionMetaclass(type):

  def __call__(cls, *args):
    flat = []
    for a in args:
      if isinstance(a, IntersectionType):
        flat.extend(a.__args__)
      else:
        flat.append(a)
    dedup = []
    for a in flat:
      if a not in dedup:
        dedup.append(a)
    key = frozenset(dedup)
    if key in _intersection_cache:
      return _intersection_cache[key]
    name = " & ".join(getattr(a, "__name__", str(a)) for a in dedup)
    inst = super().__call__(name, (), {})
    inst.__args__ = tuple(dedup)
    _intersection_cache[key] = inst
    return inst


class IntersectionType(type, metaclass=_IntersectionMetaclass):
  """Represents a type intersection (T1 & T2 & ...) using Python type protocol."""

  def __instancecheck__(cls, instance):
    return all(isinstance(instance, t) for t in cls.__args__)

  def __subclasscheck__(cls, subclass):
    return all(issubclass(subclass, t) for t in cls.__args__)

  def require(cls, other, *args, **kwargs):
    return require(other, cls)

  def __and__(cls, other):
    return IntersectionType(*cls.__args__, other)

  def __rand__(cls, other):
    return IntersectionType(other, *cls.__args__)

  def __repr__(cls):
    return cls.__name__

  def __eq__(cls, other):
    if isinstance(other, IntersectionType):
      return set(cls.__args__) == set(other.__args__)
    return False

  def __hash__(cls):
    return hash(frozenset(cls.__args__))


class _Contract(type):
  """Metaclass adding type intersection (&) to types."""

  def __and__(cls, other):
    return IntersectionType(cls, other)

  def __rand__(cls, other):
    return IntersectionType(other, cls)


def _contract_name(contract):
  if isinstance(contract, _Coercion):
    return repr(contract)
  if isinstance(contract, IntersectionType):
    return " & ".join(_contract_name(a) for a in contract.__args__)
  origin = typing.get_origin(contract)
  if origin is typing.Union or isinstance(contract, types.UnionType):
    args = typing.get_args(contract) if origin is typing.Union else contract.__args__
    return " | ".join(_contract_name(a) for a in args)
  return getattr(contract, "__name__", str(contract))


class _Coercion(type):
  """Metaclass for explicit custom type _Coercions: (source) -> (target)."""

  def __instancecheck__(cls, instance):
    if not satisfies(instance, cls.source):
      return False
    try:
      coerced = _type(instance) if isinstance(instance, str) else instance
    except Exception:
      return False
    return satisfies(coerced, cls.target)

  def __subclasscheck__(cls, subclass):
    try:
      if issubclass(subclass, Type):
        return satisfies(subclass, cls.target)
    except TypeError:
      pass
    return False

  def __rshift__(cls, other):
    return _Coercion("_Coercion", (), {"source": cls.target, "target": other})

  def require(cls, other, *args, **kwargs):
    return require(other, cls)

  def __repr__(cls):
    return f"({_contract_name(cls.source)}) -> ({_contract_name(cls.target)})"


def _coerce(source, target):
  return _Coercion("_Coercion", (), {"source": source, "target": target})


class _CoerceMetaclass(type):

  def __getitem__(cls, item):
    if isinstance(item, tuple):
      if len(item) == 2:
        return _coerce(item[0], item[1])
      raise ValueError("Coerce[...] takes 1 or 2 arguments")
    T = globals().get("Type")
    source = (str | T) if T is not None else str
    return _coerce(source, item)


class Coerce(metaclass=_CoerceMetaclass):
  """Explicit custom type _Coercion: Coerce[Target] or Coerce[Source, Target]."""
  pass


#
# The readable single-word spellings for the common pointer types
_MANGLE_ALIASES = {"const char*": "cstring", "char*": "string"}


def _camel_words(name):
  # Splits the CamelCase class spelling into the lowercase identifier words
  return [w.lower() for w in re.findall(r"[A-Z]+(?=[A-Z][a-z0-9])|[A-Z]?[a-z0-9]+|[A-Z]+", name)]


def _spelling_words(value):
  # Splits a C type spelling into the identifier words, aliasing the common
  # pointer types to their readable single-word spellings
  spelling = str(value)
  if spelling in _MANGLE_ALIASES:
    return [_MANGLE_ALIASES[spelling]]
  spelling = re.sub(r"\*+", "_ptr", spelling)
  atom = re.sub(r"[^0-9a-zA-Z]+", "_", spelling).strip("_")
  return [w for w in atom.split("_") if w]


def _parameter_words(value):
  # The identifier words spelling a single type parameter: parametrizations
  # recurse into their own words, types contribute their names, the spellings
  # of the primitives are sanitized mechanically
  if isinstance(value, Template):
    return value._words()
  if isinstance(value, bool):
    return ["true" if value else "false"]
  return _spelling_words(value)


class _PrefixShim:
  # The decoration protocol reads the prefix off its type argument - the
  # derived names have no type to decorate yet, so the outer name or the
  # empty prefix is served through this shim
  def __init__(self, prefix):
    self.prefix = prefix


class Template:
  """A deferred parametrization of a container type: `Vector[int]` spelling.

  The subscript carries the type parameters alone while the call carries the
  identity - the C identifier name - and the tuning arguments, mirroring the
  C++ separation of the template arguments from the constructor arguments.
  The call rule is uniform: naming a parametrization is calling it, wherever
  it sits - top level or inside another subscript, where the pre-constructed
  instance passes through as the parameter:

      Vector[int]("values")                     # == Vector("values", "int")
      Map[str, int]("str2int")                  # == Map("str2int", "str", "int")
      Array[int].partial(size=8)("matrix")      # tuning bound inside the subscript
      List[Vector[int]]("scores")               # the element is named on demand
      List[Vector[int]("samples")]("scores")    # or named explicitly upfront
  """

  _cache = {}

  @classmethod
  def _intern(cls, concrete, parameters, tuning):
    key = (concrete, parameters, tuning)
    template = cls._cache.get(key)
    if template is None:
      template = cls._cache[key] = Template(concrete, parameters, tuning)
    return template

  def __init__(self, concrete, parameters=(), tuning=()):
    self._cls = concrete
    self._slots = concrete._parameter_slots()
    self._parameters = tuple(parameters)
    self._tuning = tuple(tuning)

  def partial(self, **tuning):
    """Binds the tuning arguments (capacities, orders) inside the subscript itself."""
    slot_clash = set(tuning) & set(self._slots)
    if slot_clash:
      raise TraitError(f"{self!r}: {sorted(slot_clash)} are type parameters carried by the subscript, not tuning")
    tuning_clash = set(tuning) & set(dict(self._tuning))
    if tuning_clash:
      raise TraitError(f"{self!r}: {sorted(tuning_clash)} already bound via partial()")
    merged = dict(self._tuning) | tuning
    return Template._intern(self._cls, self._parameters, tuple(sorted(merged.items())))

  def _words(self):
    # The identifier components of the template-id: the parameters precede
    # the family words, the tuning follows - the components are joined by
    # the active decorator exactly like every other symbol of the type
    words = []
    for p in self._parameters:
      words += _parameter_words(p)
    words += _camel_words(self._cls.__name__)
    for k, v in self._tuning:
      words += [k, *_parameter_words(v)]
    return words

  def _derived_name(self, outer_name=None):
    # The name rides the global decoration pipeline: the outer name acts as
    # the prefix (the context anchor) and the template-id words as the
    # identifier - the snake and the camel styles fall out of the decorator
    # without any spelling logic of their own
    decorator = sys.modules[__name__].decorator
    words = self._words()
    if outer_name is not None:
      return decorator(_PrefixShim(str(outer_name)), words)
    return decorator(_PrefixShim(""), words).lstrip("_")

  def materialize(self, outer_cls=None, outer_name=None, cache=None):
    """Constructs the type this parametrization describes.

    The name resolution: the derivation from the constructing outer type (the
    outer name prefixed onto the template-id through the active decorator) or
    the bare template-id when there is no outer context. The cache deduplicates
    the materializations of the same parametrization within one construction.
    """
    if cache is not None:
      shared = cache.get(id(self))
      if shared is not None:
        return shared
    name = self._derived_name(outer_name)
    entity = self(name)
    if cache is not None:
      cache[id(self)] = entity
    return entity

  def __call__(self, name=None, **kwargs):
    if name is None:
      name = self._derived_name()
    elif not isinstance(name, str):
      raise TraitError(f"{self!r} expects the C type name as the first argument, got {name!r}")
    slot_clash = kwargs.keys() & set(self._slots)
    if slot_clash:
      raise TraitError(f"{self!r}: {sorted(slot_clash)} are type parameters bound by the subscript, not call-time arguments")
    tuning = dict(self._tuning)
    clash = tuning.keys() & kwargs.keys()
    if clash:
      raise TraitError(f"{self!r}: {sorted(clash)} already bound via partial(), remove the duplicates")
    bindings = dict(zip(self._slots, self._parameters))
    all_kwargs = {**bindings, **tuning, **kwargs}
    try:
      # The bind check is best effort: the pass-through constructors swallow
      # the parameters into *args so the signature is only inspected when it
      # spells them out
      signature = inspect.signature(self._cls.__init__)
      signature = signature.replace(parameters=[p for n, p in signature.parameters.items() if n != "self"])
      signature.bind(name, **all_kwargs)
    except TypeError as e:
      raise TraitError(f"{self!r}: {e} - the tuning parameters are supplied at the call time (possibly via partial())") from e
    except ValueError:
      pass
    return self._cls(name, **all_kwargs)

  def __repr__(self):
    params = ", ".join(repr(p) if isinstance(p, Template) else "_".join(_parameter_words(p)) for p in self._parameters)
    spelling = f"{self._cls.__name__}<{params}>"
    if self._tuning:
      spelling += "|" + ", ".join(f"{k}={v}" for k, v in self._tuning)
    return spelling


class Parametrizable:
  """Mixin granting the C++-like subscription parameterization: `Vector[int]`.

  The type parameter slots are derived from the constructor annotations - the
  parameters declared as Coercions (`element: Coerce[Type]`) are the type
  parameters, everything else (capacities, orders, backends) stays call-time
  tuning. Classes may override `_parameter_slots()` to declare the slots
  explicitly.
  """

  @classmethod
  def _parameter_slots(cls):
    slots = cls.__dict__.get("__parameter_slots__")
    if slots is not None:
      return slots
    declared = getattr(cls, "__parameter_slots__", None)
    if declared is not None:
      return declared
    # The constructors forward through the pass-through __init__s (List(*args,
    # **kwargs) and friends), so the parameter spellings accumulate across the
    # whole hierarchy: a parameter is a type slot when any constructor along
    # the chain annotates it with a Coercion - the keyword injection reaches
    # them through the same forwarding
    annotations = {}
    parameters = []
    for klass in reversed(cls.__mro__):
      init = klass.__dict__.get("__init__")
      if init is None:
        continue
      annotations.update(getattr(init, "__annotations__", None) or {})
      for name, parameter in inspect.signature(init).parameters.items():
        if name in ("self", "name") or parameter.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
          continue
        if name not in parameters:
          parameters.append(name)
    slots = []
    for name in parameters:
      annotation = annotations.get(name)
      if annotation is None:
        continue
      coercing = isinstance(annotation, _Coercion)
      if not coercing:
        origin = typing.get_origin(annotation)
        if origin is typing.Union or isinstance(annotation, types.UnionType):
          coercing = any(isinstance(a, _Coercion) for a in typing.get_args(annotation))
      if coercing:
        slots.append(name)
    result = tuple(slots)
    setattr(cls, "__parameter_slots__", result)
    return result

  @classmethod
  def __class_getitem__(cls, parameters):
    if not isinstance(parameters, tuple):
      parameters = (parameters,)
    slots = cls._parameter_slots()
    if len(parameters) > len(slots):
      raise TraitError(f"{cls.__name__} takes at most {len(slots)} type parameter(s) ({', '.join(slots)}), got {len(parameters)}")
    return Template._intern(cls, parameters, ())


class _TraitMetaclass(_Contract):
  """Metaclass for trait protocols (Comparable, Orderable, Hashable, etc.)."""

  def __instancecheck__(cls, instance):
    if isinstance(instance, type):
      return cls.__subclasscheck__(instance)
    val = getattr(instance, cls._instance_trait, False)
    if isinstance(val, property):
      return False
    return bool(val)

  def __subclasscheck__(cls, subclass):
    val = getattr(subclass, cls._instance_trait, False)
    if isinstance(val, property):
      return False
    return bool(val)

  def require(cls, other, *args, **kwargs):
    return require(other, cls)

  def __repr__(cls):
    return cls.__name__


class _Trait(metaclass=_TraitMetaclass):
  pass


class Constructible(_Trait):
  _instance_trait = "constructible"


class DefaultConstructible(_Trait):
  _instance_trait = "default_constructible"


class Emplaceable(_Trait):
  _instance_trait = "emplaceable"


class Destructible(_Trait):
  _instance_trait = "destructible"


class Copyable(_Trait):
  _instance_trait = "copyable"


class Moveable(_Trait):
  _instance_trait = "moveable"


class Swappable(_Trait):
  _instance_trait = "swappable"


class Comparable(_Trait):
  _instance_trait = "comparable"


class Orderable(_Trait):
  _instance_trait = "orderable"


class Hashable(_Trait):
  _instance_trait = "hashable"


class ZeroInitializable(_Trait):
  _instance_trait = "zero_initializable"


def _materialize_arguments(cls, args, kwargs):
  # The parametrizations found among the constructing arguments are materialized
  # on the spot, deriving their names from the type being constructed - this is
  # what lets a parametrization be used directly as a nested type parameter
  # (List[Vector[int]]("scores")) without naming the inner instantiation upfront.
  # The per-construction cache shares one parametrization used by several
  # parameters of the same type (the record fields spelling)
  outer_name = args[0] if args else kwargs.get("name")
  cache = {}

  def walk(value):
    if isinstance(value, Template):
      return value.materialize(outer_cls=cls, outer_name=str(outer_name), cache=cache)
    if isinstance(value, tuple):
      return tuple(walk(x) for x in value)
    if isinstance(value, list):
      return [walk(x) for x in value]
    if isinstance(value, dict):
      return {k: walk(v) for k, v in value.items()}
    return value

  new_args = args if len(args) <= 1 else (args[0], *(walk(a) for a in args[1:]))
  new_kwargs = {k: walk(v) for k, v in kwargs.items()}
  return new_args, new_kwargs


def _has_template(value):
  if isinstance(value, Template):
    return True
  if isinstance(value, (tuple, list)):
    return any(_has_template(x) for x in value)
  if isinstance(value, dict):
    return any(_has_template(v) for v in value.values())
  return False


class _StageConstructorMetaclass(_Contract):

  def __call__(cls, *args, **kwargs):
    if _has_template(args[1:]) or _has_template(kwargs):
      args, kwargs = _materialize_arguments(cls, args, kwargs)
    obj = super().__call__(*args, **kwargs)
    obj.__setup__()
    obj.__register__()
    return obj


# Descriptor binding to the class when accessed on the class and to the instance when accessed on an instance
class binder:

  def __init__(self, fn):
    self.fn = fn

  def __get__(self, instance, owner=None):
    target = owner if instance is None else instance
    return functools.partial(self.fn, target)


# Mixin for types which support all operations
class _Traitful:

  @property
  def constructible(self):
    return True
  
  @property
  def default_constructible(self):
    return self.constructible and getattr(self, "create", None) is not None and len(self.create.parameters) == 1

  @property
  def emplaceable(self):
    return self.constructible

  @property
  def constructor_parameters(self):
    if not hasattr(self, "create") or self.create is None or not hasattr(self.create, "parameters"):
      return {}
    from itertools import islice
    return {str(name): param for name, param in islice(self.create.parameters.items(), 1, None)}

  @property
  def destructible(self):
    return True

  # The value traits are derived from the presence of the operation implementations:
  # a type carries whatever operations it has actually defined and nothing else. The
  # optimistic defaults would render the declarations without the bodies crashing the
  # generation or linking for the types which never supplied them
  @property
  def copyable(self):
    return _defined(getattr(self, "copy", None))

  @property
  def moveable(self):
    # A type is movable when it either supplies its own move or when the move is derivable:
    # the default construction manufactures the pristine shell which the swap then exchanges
    # with the source leaving the source in the pristine state as well
    if _defined(getattr(self, "move", None)):
      return True
    return self.default_constructible and self.swappable

  # Swappability is the weaker exchange trait: swapping exchanges the representations of two
  # complete values so both sides remain valid afterwards - unlike move it requires no pristine
  # state to be left behind and is therefore available to some types which are not moveable
  @property
  def swappable(self):
    return True

  @property
  def comparable(self):
    return _defined(getattr(self, "equal", None))

  @property
  def orderable(self):
    return _defined(getattr(self, "compare", None))

  @property
  def hashable(self):
    return _defined(getattr(self, "hash", None))

  # The zero representation of the value is a valid pristine state which makes the bulk
  # default initialization possible through the zeroed allocations alone
  @property
  def zero_initializable(self):
    return False

  # Fluent requirement check on the target type or instance
  @binder
  def require(obj, contract, *args, **kwargs):
    return require(obj, contract)


class TraitError(TypeError, ValueError):
  pass


def satisfies(target, contract):
  if isinstance(target, type):
    try:
      return issubclass(target, contract)
    except TypeError:
      return False
  try:
    if isinstance(target, contract):
      return True
  except TypeError:
    pass
  if isinstance(target, str):
    try:
      coerced = _type(target)
      return isinstance(coerced, contract)
    except Exception:
      return False
  return False


def require(target, contract, *args, param=None, **kwargs):
  if isinstance(contract, IntersectionType):
    for t in contract.__args__:
      require(target, t, *args, param=param, **kwargs)
    return target

  if not satisfies(target, contract):
    cname = _contract_name(contract)
    tname = getattr(target, "__name__", type(target).__name__)
    prefix = f"Parameter '{param}': " if param else ""
    raise TraitError(f"{prefix}expected {cname}, got {tname}")

  return target


def _extract_coercion(contract):
  if isinstance(contract, _Coercion):
    return contract
  origin = typing.get_origin(contract)
  if origin is typing.Union or isinstance(contract, types.UnionType):
    args = typing.get_args(contract) if origin is typing.Union else contract.__args__
    for a in args:
      if isinstance(a, _Coercion):
        return a
  return None


def enforced(fn):
  sig = inspect.signature(fn)
  @functools.wraps(fn)
  def wrapper(*args, **kwargs):
    bound = sig.bind(*args, **kwargs)
    bound.apply_defaults()
    for name, val in bound.arguments.items():
      if name == "self":
        continue
      param = sig.parameters[name]
      if param.annotation is not inspect.Parameter.empty:
        contract = param.annotation
        if val is None and param.default is None:
          continue
        require(val, contract, param=name)
        coercion = _extract_coercion(contract)
        if coercion is not None and isinstance(val, str) and satisfies(val, coercion):
          bound.arguments[name] = _type(val)
    return fn(*bound.args, **bound.kwargs)
  return wrapper




class _VisibilityManager:

  def __init__(self, *args, visibility="public", **kwargs):
    super().__init__(*args, **kwargs)
    self.visibility = visibility

  @property
  def public(self):
    return self.visibility == "public"
  
  @property
  def private(self):
    return self.visibility == "private"

  @property
  def internal(self):
    return self.visibility == "internal"


_optional_group_names = {
  "sorting_operations": "Sortable",
  "bisection_operations": "Bisectable",
  "algebraic_operations": "AlgebraicSet",
  "formatting_operations": "Formatting",
}


def _optional_group_note(group):
  return f"An optional operation belonging to the {_optional_group_names.get(group)} function group."


class _Documented(Entity, _VisibilityManager):
  
  def __init__(self, *args, brief=None, description=None, optional_group=None, **kwargs):
    super().__init__(*args, **kwargs)
    self.__manage_attr("brief", brief)
    self.__manage_attr("description", description)
    self.__manage_attr("optional_group", optional_group)

  def __manage_attr(self, attr, value):
    if value:
      setattr(self, attr, value)
    elif not hasattr(self.__class__, attr):
      setattr(self, attr, None)

  # Display name of the type in the rendered documentation. The default is the
  # exact C identifier so the generated markup references the concrete expanded
  # symbols; the generic (template-like) presentation is supplied by the
  # documentation sub-project which overrides this property per type
  @property
  def _doxygen_type(self):
    return self.name if hasattr(self, "name") else str(self)
  
  def _render_documentation(self, stream, header):
    if self.public:
      # If no brief is specified, this means no description as well as the most likely case
      if self.brief:
        stream.append(f"/** @public\n@brief {self.brief}\n")
        self._render_description(stream)
        stream.append("*/\n")
      else:
        stream.append("/** @public\n")
        self._render_description(stream)
        stream.append("*/\n")
    elif header:
      stream.append("/** @private */\n")

  def _render_description(self, stream):
    if self.description:
      # The descriptions are authored nested into the Python source indentation which
      # Doxygen's Markdown would otherwise treat as the indented code blocks relative
      # to the least indented lines of the comment - leaving the embedded commands
      # unrecognized and rendered verbatim - so normalize the common prefix away
      stream.append(textwrap.dedent(self.description))
    if self.optional_group:
      stream.append(f"\n_{_optional_group_note(self.optional_group)}_\n")


#
class _GroupRenderer(_Documented):

  # A documented type owning a doxygen group. The group identifier is the type
  # name so the member @ingroup references and the @defgroup declaration always
  # agree while the group title carries the display name of the type
  def _render_description(self, stream):
    super()._render_description(stream)
    stream.append(f"\n@defgroup {self.name} {self._doxygen_type}\n")


#
class _AliasRenderer(_GroupRenderer):
  
  # Value types which bear no structure of their own (e.g. String wrapping a
  # plain char*) still render their type-level documentation and group once
  def render_declarations(self, stream, header):
    super().render_declarations(stream, header)
    if header:
      self._render_documentation(stream, header)


#
class Type(_Documented, Entity, _VisibilityManager, metaclass=_StageConstructorMetaclass):

  @classmethod
  def __class_getitem__(cls, target):
    return Coerce[str | Type, target]

  @binder
  def require(obj, contract, *args, **kwargs):
    return require(obj, contract)

  def __setup__(self):
    # Basic methods
    # The descriptions are type-agnostic because every type inherits them through
    # method_from()/macro_from() - the concrete declarations keep the parameter names
    # of these prototypes so the rendered @param entries always match the signatures
    
    self.create = Callable(None, {"target": out(self)}, constraint=lambda: self.constructible, brief="Create the value with default parameters",
      description="""
        Constructs the value in place over the uninitialized target storage. Any previous
        resources held by target must have been destroyed or reset before calling create.
        Every type inherits this operation; the concrete construction semantics are the
        ones of the type.

        @param[out] target the storage area in which to construct the value
      """)
    
    self.destroy = Callable(None, {"target": self}, constraint=lambda: self.destructible, brief="Destroy the value",
      description="""
        Releases the resources held by the value leaving it invalid - it must be reconstructed
        before any further use. Destroying a trivial value-less type is a no-op.

        @param[in] target the value to destroy - the released resources leave the value invalid
      """)
    
    self.copy = Callable(None, {"target": out(self), "source": self}, constraint=lambda: self.copyable, brief="Create a copy of the value",
      description="""
        Constructs the target as an independent copy of the source - the two values do not
        share any resources afterwards. Every type inherits this operation through the
        method_from()/macro_from() forwarding.

        @param[out] target the value to construct as the copy
        @param[in] source the value to copy
      """)
    
    self.move = Callable(None, {"target": out(self), "source": out(self)}, constraint=lambda: self.moveable, brief="Move the value to a new location",
      description="""
        Transfers the source contents to the target leaving the source in a valid empty
        state - typically a cheaper pointer transfer than the copy.

        @param[out] target the value to construct as the destination
        @param[in,out] source the value to move from - left in a valid empty state
      """)
    
    self.swap = Callable(None, {"left": inout(self), "right": inout(self)}, constraint=lambda: self.swappable, brief="Swap two values",
      description="""
        Exchanges the contents of the two values - for the handle-like types it is a constant
        time exchange of the internal pointers requiring no pristine state on either side.

        @param[in,out] left the first value
        @param[in,out] right the second value
      """)
    
    self.equal = Callable("int", {"left": self, "right": self}, constraint=lambda: self.comparable, brief="Compare two values by equality",
      description="""
        Checks the two values for equality per the type equality semantics - required to be
        consistent with the hash so the equal values always compare and hash alike.

        @param[in] left the first value
        @param[in] right the second value
        @return non-zero if the values are equal and zero otherwise
      """)
    
    self.compare = Callable("int", {"left": self, "right": self}, constraint=lambda: self.orderable, brief="Compute ordering relation of two values",
      description="""
        Establishes the strict weak ordering of the two values per the type ordering
        semantics - the ordering on which ordered containers and sorting rely.

        @param[in] left the first value
        @param[in] right the second value
        @return a negative value, zero or a positive value as the first value is less than, equal to or greater than the second one
      """)
    
    self.hash = Callable("size_t", {"target": self}, constraint=lambda: self.hashable, brief="Compute a hash of the value",
      description="""
        Computes a hash of the value over the hasher of the enclosing module - the equal
        values are guaranteed to produce the same hash making it usable by the hash-based
        containers.

        @param[in] target the value to hash
        @return the hash of the value - equal values always hash alike
      """)
    
    # Methods used by the hash-based containers
    self.hash_lookup_hash = lambda *args: self.hash(*args)
    self.hash_lookup_equal = lambda *args: self.equal(*args)
  
  def __register__(self): pass
  
  def variable(self, name):
    return Variable(self, name)

  @property
  def value_type(self):
    # A value of a type is by default its rvalue - pointer-backed types override this
    return self.rvalue_type


def _hidden_prefix(s, hidden):
  m = re.match("^(_*)(.*)", s)
  u = m.group(1)
  if not u and hidden:
    u = "_" # Prepend single underscore for a symbol marked hidden that is not already underscored
  return u + m.group(2)


# _snake_case identifier decorator
def snake_decorator(type, identifier, hidden=False):
  ids = []
  if identifier:
    ids = [identifier] if isinstance(identifier, str) else [*identifier]
  return _hidden_prefix("_".join([str(type.prefix)] + ids), hidden)


# CamelCase identifier decorator
def camel_decorator(type, identifier, hidden=False):
  ids = []
  if identifier:
    ids = [identifier] if isinstance(identifier, str) else [*identifier]
  return _hidden_prefix(str().join([str(type.prefix)] + [s[0].upper()+s[1:] for s in ids]), hidden)


# Global decorator used by all named type descentants unless overridden locally
decorator = camel_decorator


# Mixin for named types which can have methods/components/attributes etc.
class _Named(Type):
  
  def __init__(self, name, *args, prefix=None, decorator=None, **kwargs):
    super().__init__(*args, **kwargs)
    self.name = str(name)
    self.prefix = prefix if prefix else self.name
    self.decorator = decorator if decorator else sys.modules[__name__].decorator
    self.__attributes = set()
    if isinstance(self, Composite) and not isinstance(self, Indirection) and self.public:
      _composite_cache[self.name] = self


  #
  def method(self, result, identifier, parameters, *args, hidden=False, attribute=None, abstract=None, type=None, **kwargs):
    x = Function(
      result,
      self.decorate(identifier, hidden=hidden),
      parameters,
      *args,
      abstract=abstract if abstract else False,
      type=self if type is None else type,
      **kwargs
    )
    # Method by itself does not depend on its owning type - only though explicit parameters
    attribute = self._decorate_attribute(attribute if attribute else identifier)
    self.__attributes.add(attribute) # Record attribute name which holds the method object
    setattr(self, attribute, x)
    return x

  #
  def macro(self, attribute, *args, **kwargs):
    self.__attributes.add(attribute) # Record attribute name which holds the method object
    setattr(self, attribute, x := Macro(*args, **kwargs))
    return x
  
  #
  def macro_from(self, attribute, *args, **kwargs):
    m = getattr(self, attribute)
    return self.macro(attribute, m._result, m._parameters, *args, **{**m._forward_kwargs, **kwargs})
    
  #
  def method_from(self, identifier, *args, attribute=None, **kwargs):
    m = getattr(self, attribute := self._decorate_attribute(attribute if attribute else identifier))
    return self.method(m._result, identifier, m._parameters, *args, constraint=m.constraint, attribute=attribute, type=self, **{**m._forward_kwargs, **kwargs})

  #
  def field_setter(self, name):
    # The operation replacing the contents of the named field with a value: the
    # types generating the accessors name it following the house set_<field> spelling
    x = getattr(self, "set_" + str(name), None)
    return x if isinstance(x, Callable) else None
  
  #
  def decorate(self, *args, **kwargs):
    identifier = args if len(args) > 1 else args[0]
    return self.decorator(self, identifier, **kwargs)

  def _decorate_component(self, suffix, abbreviate=True, hidden=True):
    if abbreviate:
      if isinstance(suffix, str):
        x = suffix[0]
      else:
        x = "".join([x[0] for x in suffix])
      return f"{self.decorate(None, hidden=hidden)}{x}"
    else:
      return self.decorate(suffix, hidden=hidden)
  
  def _decorate_attribute(self, identifier):
    match identifier:
      case str(): return identifier
      case list() | tuple(): return "_".join(identifier)

  # 
  def __str__(self):
    return self.name
  
  def __register__(self):
    self.references.update([t for x in self.__attributes if hasattr(self, x) and (t := getattr(self, x)) is not None and t.active])


#
class Primitive(_Named, _Traitful):

  def __init__(self, *args, **kwargs):
    super().__init__(*args, **kwargs)
    if not self.name in _type_cache:
      _type_cache[self.name] = self

  def __setup__(self):
    super().__setup__()
    self.macro_from("create", lambda target: f"({target}) = 0")
    self.macro_from("copy", lambda target, source: f"({target}) = ({source})")
    self.macro_from("move", lambda target, source: f"({target}) = ({source})")
    self.macro_from("swap", lambda left, right: f"{{ {self} _primitive_temporary = {left}; ({left}) = ({right}); ({right}) = (_primitive_temporary); }}")
    self.macro_from("equal", lambda left, right: f"({left} == {right})")
    self.macro_from("compare", lambda left, right: f"({left} == {right} ? 0 : ({left} < {right} ? -1 : +1))")
    self.macro_from("hash", lambda target: f"(size_t)({target})")
    
  @property
  def destructible(self):
    # Primitive types almost always bear no destructor
    return False

  @property
  def zero_initializable(self):
    # The zero representation of a primitive is a valid pristine shell - the destructor
    # bearing descendants must override this along with declaring their empty state
    return True

  @property
  def rvalue_type(self):
    return self

  @property
  def lvalue_type(self):
    return self

  @property
  def in_type(self):
    return self

  @functools.cached_property
  def out_type(self):
    return Indirection(self)

  @property
  def inout_type(self):
    return self.out_type

  @functools.cached_property
  def view_type(self):
    return Indirection(self, constant=True)


#
class Composite(_Named, _Traitful):

  # FIXME
  # should the composite be returned as a bare struct or constant pointer to it?
  # The latter case allows function call chaining for in parameters
  
  def __setup__(self):
    super().__setup__()
    
    self.method_from("create")
    self.method_from("destroy")
    self.method_from("copy")
    self.method_from("move")
    self.method_from("equal")
    self.method_from("compare")
    self.method_from("hash")
    
    # The swap is hidden into the translation unit - primitives themselves do not expose it publicly
    self.method_from("swap", hidden=True, visibility="internal")
    with self.swap as m:
      # Exchanging the whole representations keeps both values valid - for the containers
      # this is the O(1) bookkeeping exchange regardless of the element type
      m.code = lambda m: f"""
        #ifdef __POCC__
          volatile /* A workaround for the Pelles C 14.50 optimization bug */
        #endif
        {self} temp;
        temp = *left;
        *left = *right;
        *right = temp;
      """

    # The move is derived for the types capable of manufacturing the pristine shell by the
    # default construction and exchanging the contents by swapping - the explicit move
    # definitions of the concrete types take precedence. Defer the default-constructible
    # check to constraint evaluation so a subclass redefining create() with parameters
    # disables the derived move cleanly instead of rendering an invalid call.
    def _derived_move(m):
      return f"""
        {self.create(m.target)};
        {self.swap(m.target, m.source)};
      """
    with self.move as m:
      m.code = _derived_move
      m.constraint = lambda m=m: (self.default_constructible and self.swappable) if m.code is _derived_move else self.moveable

  @property
  def rvalue_type(self):
    return self

  @property
  def lvalue_type(self):
    return self

  @functools.cached_property
  def in_type(self):
    return Indirection(self, constant=True)

  @functools.cached_property
  def out_type(self):
    return Indirection(self)

  @property
  def inout_type(self):
    return self.out_type

  @property
  def view_type(self):
    return self.in_type


class _StructRenderer(_GroupRenderer):

  opaque = True # Structs are opaque by default

  def _render_struct(self, stream, header):
    self._render_documentation(stream, header)
    if not isinstance(self, Indirection):
      if self.public:
        stream.append(f"/** @ingroup {self.name} */\n")
      else:
        stream.append("/** @private */\n")
      stream.append(f"typedef struct {self.name} {self.name};\n")
      if self.public:
        if self.opaque:
          stream.append(f"/**\n  @ingroup {self.name}\n  @brief The opaque handle representing @ref {self} value.\n*/\n")
        else:
          stream.append(f"/** @ingroup {self.name} */\n")
      else:
        stream.append("/** @private */\n")

  def render_declarations(self, stream, header):
    super().render_declarations(stream, header)
    # Structures are expected to be rendered in the interface header
    # even for internal types since they can be a part of more acessible structures
    # treated by the public inline code
    if header:
      self._render_struct(stream, header)


# Abstract class for renderable contents, basically a str-like type
class Statement:

  def __init__(self, contents, *args, **kwargs):
    super().__init__(*args, **kwargs)
    self.contents = str(contents)

  def __str__(self):
    return self.contents


# The placeholder for a statement a block-bound variable has already emitted in
# place: spelling it in text would duplicate or displace the statement, so the
# conversion is an error - the function-style call renders the same operation as text
class _Emitted(Statement):

  def __str__(self):
    raise ValueError("the operation is already emitted into its block - use the function-style call to render it as text")


def _indirection(obj):
  return t.indirection if isinstance(t := _type(obj), Indirection) else 0


def _indifference(lt, rt):
  return _indirection(lt) - _indirection(rt)


# Abstract class representing a typed value of unspecified contents which can be passed to callable
class Value:
  
  def __init__(self, type, *args, **kwargs):
    super().__init__(*args, **kwargs)
    self.type = _type(type)

  def bind(self, type):
    if (i := _indifference(self.type, type)) < 0:
      raise ValueError(f"can not dereference value {self} with & operator")
    return "*"*i


# Class representing a typed value with generic renderable contents
class Expression(Value, Statement):

  def bind(self, type):
    return super().bind(type) + self.contents


#
class Literal(Expression):
  
  def bind(self, type):
    return self.contents


#
def string(value):
  return StringLiteral(value)


#
class StringLiteral(Literal):

  def __init__(self, value, *args, **kwargs):
    super().__init__(Indirection("char", constant=True), f'"{value}"')


#
def char(obj):
  return CharacterLiteral(obj)


#
class CharacterLiteral(Literal):

  def __init__(self, value, *args, **kwargs):
    super().__init__("char", f"'{str(value)[0]}'")


def _operable(type):
  # Whether the type carries the operations of its own as opposed to a bare
  # pointer spelling wrapping another type
  return any(isinstance(x, (Function, Macro)) for x in vars(type).values())


def _subject(type):
  # The operations belong to the value type: a pointer-spelled lvalue which is
  # not a type of its own (a by-reference parameter, a plain pointer variable)
  # exposes the operations of its base
  t = _type(type)
  return t.type if isinstance(t, Indirection) and not _operable(t) else t


def _leading(operation, subject):
  # The operation acts on the value when its leading formal parameter addresses
  # it: the type spelled bare or wrapped into a parameter kind, or the pointer to
  # the handle of a reference type
  types = getattr(operation, "_parameters", None)
  if not types:
    return False
  t = next(iter(types.values()))
  if isinstance(t, Callable.Parameter):
    t = t.type
  return t is subject or getattr(t, "origin", None) is subject


# Class for representing the C variable - the generation-time stand-in for a C
# object, the instance: the operations of its type are reachable as the bound
# methods and the fields the type declares as the nested instances
class Variable(Value):

  def __init__(self, type, name, *args, subject=None, **kwargs):
    super().__init__(type, *args, **kwargs)
    self.name = str(name)
    if subject is not None:
      self.subject = subject # The type whose operations the variable exposes when it differs from the lvalue type
    # The statement sink receiving the void operations invoked on the variable -
    # set last: the assignment to a field is recognized on a fully built variable alone
    self.block = None

  def bind(self, type):
    i = _indifference(self.type, type)
    if i < -1:
      raise ValueError(f"too many & addressing operations requested for {self}")
    return f"&{self.name}" if i == -1 else "*"*i + self.name
    
  @property
  def definition(self):
    return f"{self.type} {self.name}"

  def subject_type(self):
    # The type whose operations the variable exposes: the lvalue type itself or,
    # for a pointer-spelled lvalue, its base - resolved on the first use so the
    # variables never dispatched pay nothing for it
    subject = self.__dict__.get("subject")
    if subject is None:
      subject = self.__dict__["subject"] = _subject(self.type)
    return subject

  def _operation(self, type, name, receiver=None):
    # The operation of the type acting on this value: bound when its leading
    # parameter addresses the value, passed through as is otherwise; the nested
    # types are passed through as well
    if name in vars(type):
      x = getattr(type, name)
      if isinstance(x, Callable):
        return _Bound(x, self if receiver is None else receiver) if _leading(x, type) else x
      if isinstance(x, Type):
        return x
    return None

  def _member(self, type, name):
    # A field is the nested instance spelled over the member access on this
    # value: the dot for the struct lvalue, the arrow for the pointer to it; a
    # field of a field extends the member chain - a postfix expression of its own
    # needs no parenthesizing, unlike an arbitrary spelling of the parent
    depth = _indirection(self.type)
    chain = self.__dict__.get("_Variable__member") or self.name.isidentifier()
    if depth == 0:
      spelling = f"{self.name}.{name}" if chain else f"({self}).{name}"
    else:
      pointer = self.name if depth == 1 else f"({'*' * (depth - 1)}{self.name})"
      spelling = f"{pointer}->{name}" if chain else f"({'*' * depth}{self}).{name}"
    x = _type(type).variable(spelling)
    x.block = self.block
    x.__dict__["_Variable__member"] = True
    return x

  def __getattr__(self, name):
    # Only the attributes missing from the regular lookup land here - the own
    # attributes are served above; the interpreter protocol probes spell dunders
    # and never reach the type
    if name.startswith("__"):
      raise AttributeError(f"{type(self).__name__} object has no attribute {name!r}")
    subject = self.subject_type()
    x = self._operation(subject, name)
    if x is None and isinstance(subject, Indirection) and name not in vars(subject):
      # A reference handle carries no operation of its own: the operations of the
      # type it references act on the referenced value
      receiver = subject.type.variable(f"(*{self})")
      receiver.block = self.block
      x = self._operation(subject.type, name, receiver)
    if x is None:
      fields = getattr(subject, "fields", None)
      if fields is not None and name in fields:
        return self._member(fields[name], name)
      raise AttributeError(f"{subject} exposes neither an operation nor a field named {name!r}")
    return x

  def __setattr__(self, name, value):
    # Assigning to a field replaces its contents - recognized on a fully built
    # variable alone so the own attributes set during the construction are never
    # mistaken for the fields of the same spelling
    if "block" in self.__dict__:
      subject = self.subject_type()
      fields = getattr(subject, "fields", None)
      if fields is not None and name in fields:
        if name in self.__dict__:
          raise AttributeError(f"field {name!r} of {subject} collides with Variable attribute {name!r}; use {self.name}.fields.{name} or {self.name}.field({name!r})")
        return self._assign(subject, _type(fields[name]), name, value)
    super().__setattr__(name, value)

  @property
  def fields(self):
    """Collision-free accessor for declared fields (e.g. `v.fields.name`)."""
    return _Fields(self)

  def field(self, name):
    """Return a member variable for the declared field `name` without attribute collisions."""
    return getattr(self.fields, name)

  def _store(self, value):
    # Stores the value into this uninitialized slot: the expression-realized
    # types assign their copies inline, a bare pointer slot takes the plain
    # assignment, the composite values are copy constructed
    type = self.type
    if isinstance(type, Indirection) and not _operable(type):
      subject = self.subject_type()
      if isinstance(subject, Indirection) and _operable(subject):
        type = subject
    copy = getattr(type, "copy", None)
    if isinstance(copy, Macro):
      return copy(self, value)
    if isinstance(type, Indirection) and not _operable(type):
      return Statement(f"({self}) = ({_value(value)})")
    if copy is None:
      raise ValueError(f"{type} carries no copy operation")
    return copy(self, value)

  def _assign(self, subject, type, name, value):
    # The assignment goes through the setter when the type provides one - it
    # destroys the previous contents and guards the self-aliasing. The field
    # holds a live value, so without the setter only the trivially assignable
    # fields accept the plain store - a composite would have its previous
    # value leaked by the bare copy construction
    if self.block is None:
      raise TypeError(f"assignment to the field {name} of {self} needs a statement sink - bind the variable to a block first")
    setter = subject.field_setter(name)
    if setter is not None and setter.active:
      statement = setter(self, value)
    elif _trivial(type):
      statement = self._member(type, name)._store(value)
    else:
      raise TraitError(f"cannot assign to the field {name} of type {type} - no setter and no plain copy, destroy and copy the field explicitly")
    self.block.append(statement)
  
  def __str__(self):
    return self.name
  

class _Fields:
  """Collision-free accessor for a C value's declared fields."""

  def __init__(self, variable):
    object.__setattr__(self, "_variable", variable)

  def __getattr__(self, name):
    if name.startswith("__"):
      raise AttributeError(f"{type(self).__name__} object has no attribute {name!r}")
    var = object.__getattribute__(self, "_variable")
    subject = var.subject_type()
    fields = getattr(subject, "fields", None)
    if fields is not None and name in fields:
      return var._member(fields[name], name)
    raise AttributeError(f"{subject} exposes no field named {name!r}")

  def __setattr__(self, name, value):
    var = object.__getattribute__(self, "_variable")
    subject = var.subject_type()
    fields = getattr(subject, "fields", None)
    if fields is not None and name in fields:
      return var._assign(subject, _type(fields[name]), name, value)
    raise AttributeError(f"{subject} exposes no field named {name!r}")


def _trivial(type):
  # A bare pointer slot carries no operations of its own and is replaced by plain assignment.
  if isinstance(type, Indirection) and not _operable(type):
    return True
  # An owning (destructible) type always needs its copy operation even when realized as a macro
  # (e.g. String), so resources are neither aliased nor leaked.
  if getattr(type, "destructible", False):
    return False
  return isinstance(getattr(type, "copy", None), Macro)


# The type operation with its leading parameter bound to the variable: the
# invocation renders the very same statement or expression the function-style
# call does with the variable passed as the first argument
class _Bound:

  def __init__(self, operation, variable):
    self.operation = operation
    self.variable = variable

  def __call__(self, *arguments):
    result = self.operation(self.variable, *arguments)
    block = self.variable.block
    if block is not None and isinstance(result, Statement) and not isinstance(result, Expression):
      # A void operation on a block-bound variable is a statement - it is emitted
      # in place, at the point of the call
      block.append(result)
      return _Emitted(str())
    return result


def _terminated(text):
  # Whether a hand-written statement carries its own terminator: a block opener
  # or closer, a preprocessor line, a label or an already closed statement needs
  # no semicolon
  text = text.rstrip()
  return not text or text.endswith((";", "{", "}", ":")) or text.lstrip().startswith("#")


# The statement sink: collects the statements the bound variables emit along with
# the text added by hand, the local declarations hoisted to the top of the block
# as ANSI C demands; renders as the block contents ready for a function body or
# a test unit
class Block(Statement):

  def __init__(self, *variables, indent="  ", **kwargs):
    super().__init__(str(), **kwargs)
    self.declarations = []
    self.statements = []
    self.indent = indent
    self.names = set()
    self.bind(*variables)

  def bind(self, *variables):
    # Routes the void operations of the variables to this block - a function
    # stands for its formal parameters; the names are reserved so the generated
    # locals never shadow them
    for x in variables:
      for v in (x.arguments if isinstance(x, Function) else (x,)):
        v.block = self
        self.names.add(v.name)
    return self

  def declare(self, *definitions):
    # Hoists the hand-written declarations to the top of the block
    self.declarations.extend(str(x) for x in definitions)
    return self

  def local(self, type, name=None, init=None):
    # Declares a local of the type and returns it bound to this block; the name
    # is derived from the type spelling when not given. The initializer is
    # rendered as the part of the declaration while the block holds no
    # statements yet - afterwards ANSI C would evaluate it ahead of them, so the
    # plain declaration is hoisted instead and the value is assigned in place
    type = _type(type)
    if name is None:
      name = self._unique(type)
    else:
      self.names.add(str(name))
    x = type.variable(name)
    # Non-trivial values initialized from an existing lvalue or view must always go through
    # _store() (copy construction) so resources are never shallow-aliased. Only an owned
    # return Expression matching `type` may initialize directly in a declaration.
    copy_init = init is not None and not _trivial(type) and not (isinstance(init, Expression) and _indifference(type, init.type) == 0)
    in_place = init is not None and (bool(self.statements) or copy_init)
    if init is None or in_place:
      self.declarations.append(x.definition)
    else:
      self.declarations.append(f"{x.type} {x.name} = {init}")
    self.bind(x)
    if in_place:
      try:
        statement = x._store(init)
      except ValueError as e:
        raise TraitError(f"cannot initialize the local {x} of type {type} in place from {init}: {e} - declare it before the first statement of the block") from e
      self.append(statement)
    return x

  def _unique(self, type):
    # The numbered spelling of the type: a bare type name is often a keyword
    base = "_".join(_spelling_words(type))
    n = 1
    while (name := f"{base}_{n}") in self.names:
      n += 1
    self.names.add(name)
    return name

  def append(self, *statements):
    # Adds the statements: the already emitted ones are skipped, the bare text
    # gets its semicolon unless it carries a terminator of its own
    for x in statements:
      if isinstance(x, _Emitted):
        continue
      text = str(x).strip()
      if "\n" in text:
        # A multi-line statement is authored nested into the Python source
        # indentation - the common prefix is normalized away just like the
        # descriptions are, the braces nest the lines from there
        text = textwrap.dedent(text)
      if text and not _terminated(text):
        text += ";"
      if text:
        self.statements.append(text)
    return self

  def __iadd__(self, statements):
    # The augmented assignment delivers a comma list as a single tuple
    return self.append(*(statements if isinstance(statements, (tuple, list)) else (statements,)))

  def __str__(self):
    if not self.declarations and not self.statements:
      return str()
    lines = [x if x.rstrip().endswith(";") else x + ";" for x in self.declarations]
    # The hand-written braces nest the lines the way the compiler would see them:
    # an opener indents what follows it, a closer is printed at the outer level
    # and undoes the indentation
    out = []
    depth = 0
    for x in lines + self.statements:
      for line in x.split("\n"):
        if line.lstrip().startswith("}"):
          depth -= 1
        out.append(textwrap.indent(line, self.indent * (depth + 1)))
        if line.rstrip().endswith("{"):
          depth += 1
    return "\n" + "\n".join(out) + "\n"


#
def _const_qualified(spelling):
  # const-qualifies the type a base spelling names: the qualifier follows the asterisks
  # when the base is itself a pointer (char* -> char* const) and precedes the specifiers
  # otherwise (unsigned -> const unsigned); an already qualified spelling is kept as is
  stripped = spelling.rstrip()
  if stripped.endswith("const"):
    return spelling
  i = stripped.rfind("*")
  if i >= 0:
    return f"{spelling[:i]}* const{spelling[i+1:]}"
  return f"const {spelling}"


#
class Indirection(Type):

  def __init__(self, type, *args, indirection=1, constant=None, levels=(), **kwargs):
    super().__init__(*args, **kwargs)
    # The const-qualified levels of the pointer chain counted from the base type: 0 is
    # the base itself, n is the n-th pointer. A lone flag cannot spell the chains built
    # over a pointer base - char* const* (a pointer to a const char*) and const char**
    # (a pointer to a const char) differ by the level the qualifier sits at, and the
    # plain prefixing of the spelling yields the latter where the former is meant
    self._const_levels = set(levels)
    if isinstance(t := _type(type), Indirection):
      self.type = t.type
      self.indirection = indirection + t.indirection
      self._const_levels.update(t._const_levels)
      if constant is not None:
        # The pointers constructed over t point at t as a whole, so the qualifier lands
        # on the outermost level of t - a pointer, unless t is the bare base itself
        self._qualify(t.indirection, constant)
    else:
      self.type = t
      self.indirection = indirection
      self._qualify(0, constant is True)
    self.origin = t # The type the indirection is built over - kept through the collapse of the nested indirections
    self.dependencies.add(self.type)

  def _qualify(self, level, value):
    if value:
      self._const_levels.add(level)
    else:
      self._const_levels.discard(level)

  @property
  def constant(self):
    # Whether the base type is const-qualified
    return 0 in self._const_levels

  def __str__(self):
    spelling = str(self.type)
    if self.constant:
      spelling = _const_qualified(spelling)
    for level in range(1, self.indirection + 1):
      spelling += "*" + (" const" if level in self._const_levels else "")
    return spelling

  #
  def constness(self, value):
    # Replaces the qualification of the base keeping the qualifications of the pointer levels
    return Indirection(self.type, indirection=self.indirection, constant=value, levels=self._const_levels - {0})
  
  #
  def variable(self, name):
    return Indirection.Variable(self, name)

  class Variable(Variable):

    def __init__(self, obj, name):
      # It makes little to no sense to define variable of const type so drop constness qualifier if it is set.
      # The handle types (the references) stay the subjects of their variables - the constness-dropped copy is not
      super().__init__(obj.constness(False), name, subject=obj if _operable(obj) else None)

    @property
    def definition(self):
      return f"{super().definition} = 0"
  
  @property
  def rvalue_type(self):
    return self.type

  @property
  def value_type(self):
    # A value of a pointer-backed type is the pointer itself - it must not be dereferenced
    return self

  @property
  def lvalue_type(self):
    return self.type

  @functools.cached_property
  def in_type(self):
    return Indirection(self.type, constant=True)

  @functools.cached_property
  def out_type(self):
    return Indirection(self.type, indirection=2)

  @property
  def inout_type(self):
    return self

  @functools.cached_property
  def view_type(self):
    # A view of a pointer-backed type is the pointer itself with const data - no extra indirection
    return self.constness(True)


#
def out(obj):
  return Callable.Out(obj)


#
def inout(obj):
  return Callable.InOut(obj)


def can_alias(type):
  """Checks whether values of the type can alias destination storage in assignment."""
  t = _type(type)
  return isinstance(t, Indirection) or (isinstance(t, Composite) and not isinstance(t, Primitive))


def alias_check(type, slot, value, equal=False):
  """Generates an expression checking whether slot and value alias.

  For Indirection types, compares the pointer values.
  For other Composite types, compares the object addresses.
  If equal=True, returns the condition for self-assignment (slot == value).
  If equal=False, returns the condition for non-aliasing (slot != value).
  """
  op = "==" if equal else "!="
  t = _type(type)
  if isinstance(t, Indirection):
    return f"(const void*)({slot}) {op} (const void*)({value})"
  return f"(const void*)&({slot}) {op} (const void*)({value})"


# Basic callable descriptor
class Callable(_Documented):
  
  def __init__(self, result, parameters, *args, constraint=lambda: True, variadic=False, **kwargs):
    super().__init__(*args, **kwargs)
    # Capture raw parameter description to be used in modeling of the descendant types
    self._result = result
    self._parameters = parameters
    self.constraint = constraint
    self.variadic = bool(variadic)
    
  @property
  def active(self):
    return self.constraint() is True

  @property
  def _result_c(self):
    return "void" if self.result is None else str(self.result)

  @property
  def signature(self):
    params = [str(t) for t in self.parameters.values()]
    if self.variadic:
      params.append("...")
    return "%s(%s)" % (self._result_c, ", ".join(params))

  def contents(self, contents):
    if self.result is None:
      return Statement(contents)
    else:
      return Expression(self.result, contents)

  # Callable optional parameters needed to be forwarded on the callable descendant creation
  @property
  def _forward_kwargs(self):
    return {
      "brief": self.brief,
      "description": self.description,
      "optional_group": self.optional_group,
      "variadic": self.variadic,
    }

  # Create function type borrowing the signature
  def functional(self, name):
    return Functional.of(name, self)
  
  class Parameter:
    def __init__(self, type):
      self.type = _type(type)
    def resolve(self, callable):
      return self.type
      
      
  class In(Parameter):
    def resolve(self, callable):
      return callable.resolve_in(self.type)
    
  class Out(Parameter):
    def resolve(self, callable):
      return callable.resolve_out(self.type)
  
  class InOut(Parameter):
    def resolve(self, callable):
      return callable.resolve_inout(self.type)

  class Result(Parameter):
    def resolve(self, callable):
      return callable.resolve_result(self.type)


#
class _Parametrized(Callable, Entity):
  
  def __init__(self, *args, **kwargs):
    super().__init__(*args, **kwargs)
    self.result = None if self._result is None or self._result == "void" else _result(self._result).resolve(self)
    self.parameters = {str(n): _parameter(t).resolve(self) for n, t in self._parameters.items()}
    self.dependencies.update(self.parameters.values())
    if not self.result is None:
      self.dependencies.add(self.result)

  def __call__(self, *arguments):
    if not self.active:
      raise ValueError(f"attempt to call disabled function {self}")
    if self.variadic:
      np = len(self.parameters)
      if (na := len(arguments)) < np:
        raise TypeError(f"{self} takes at least {np} parameter(s) but {na} given")
      fixed = [_value(argument).bind(type) for argument, type in zip(arguments[:np], self.parameters.values())]
      var = [str(argument) for argument in arguments[np:]]
      return [*fixed, *var]
    else:
      if (na := len(arguments)) != (np := len(self.parameters)):
        raise TypeError(f"{self} takes {np} parameter(s) but {na} given")
      return [_value(argument).bind(type) for argument, type in zip(arguments, self.parameters.values())]


class _Functional:

  def resolve_in(self, type):
    return type.in_type
  
  def resolve_out(self, type):
    return type.out_type
  
  def resolve_inout(self, type):
    return type.inout_type

  def resolve_result(self, type):
    return type.value_type

  def __str__(self):
    return self.name


# Pointer-to-function type
class Functional(Primitive, _Functional, _Parametrized, _VisibilityManager):

  @classmethod
  def of(self, name, callable, *args, **kwargs):
    return self(callable._result, name, callable._parameters, *args, **{**callable._forward_kwargs, **kwargs})

  def __init__(self, result, name, parameters, *args, **kwargs):
    super().__init__(name, result, parameters, *args, **kwargs)

  def __setup__(self):
    super().__setup__()
    self.compare = None # Function pointers are not orderable

  #
  def render_declarations(self, stream, header):
    if self.active:
      super().render_declarations(stream, header)
      if (header and not self.internal) or (not header and self.internal):
        self._render_documentation(stream, header)
        params = [str(t) for t in self.parameters.values()]
        if self.variadic:
          params.append("...")
        # (void) rather than the obsolescent non-prototype () - see _declaration_c
        params_str = ", ".join(params) or "void"
        stream.append(f"typedef {self._result_c} (*{self.name})({params_str});\n")

  @property
  def orderable(self):
    return False

  def variable(self, name):
    return Functional.Variable(self, name)

  class Variable(Variable):

    def __call__(self, *arguments):
      return self.type.contents(f"{self.name}(" + ", ".join(self.type(*arguments)) + ")")


#  
class Macro(_Parametrized):
  
  @classmethod
  def of(self, callable, emitter, constraint=None, **kwargs):
    return self(callable._result, callable._parameters, emitter, constraint=constraint or callable.constraint, **{**callable._forward_kwargs, **kwargs})
  
  def __init__(self, result, parameters, emitter, **kwargs):
    super().__init__(result, parameters, **kwargs)
    self.emitter = emitter

 
  def resolve_in(self, type):
    return type.rvalue_type
  
  def resolve_out(self, type):
    return type.lvalue_type
  
  def resolve_inout(self, type):
    return type.lvalue_type

  def resolve_result(self, type):
    return type.value_type

  def __call__(self, *arguments):
    return self.contents(self.emitter(*super().__call__(*arguments)))
  
  def __str__(self):
    return "->"


_active_defined = set()


def _defined(operation):
  # An operation is defined when it carries its implementation - either the macro emitter or the function body -
  # and its constraint permits it. Guard against self-referential constraints such as Type's default
  # `copy.constraint = lambda: self.copyable` calling back into `_defined(self.copy)`.
  if not (isinstance(operation, Macro) or (isinstance(operation, Function) and hasattr(operation, "code"))):
    return False
  op_id = id(operation)
  if op_id in _active_defined:
    return True
  _active_defined.add(op_id)
  try:
    return operation.constraint() is True
  finally:
    _active_defined.discard(op_id)


#
class Function(_Functional, _Parametrized, _VisibilityManager):
  
  @classmethod
  def of(self, callable, name, constraint=None, **kwargs):
    return self(callable._result, name, callable._parameters, constraint=constraint or callable.constraint, **{**callable._forward_kwargs, **kwargs})

  def __init__(self, result, name, parameters, linkage="external", abstract=None, dependencies=(), references=(), type=None, **kwargs):
    super().__init__(result, parameters, dependencies=(*dependencies, _linkage_code), references=references, **kwargs)
    self.name = str(name)
    self.linkage = linkage
    self.__abstract = abstract
    self.type = type # Object this function is attached to
    if self.type:
      self.references.add(self.type)
    self.arguments = [Variable(t, n) for n, t in self.parameters.items()] # Local variables deduced from function's formal parameters
    for x in self.arguments:
      setattr(self, x.name, x)

  def __call__(self, *arguments):
    return self.contents(f"{self.name}(" + ", ".join(super().__call__(*arguments)) + ")")

  def __repr__(self):
    return f"{self.name} {super().__repr__()}"

  @property
  def abstract(self):
    return not hasattr(self, "code") if self.__abstract is None else self.__abstract is True

  def _declaration_c(self, render_names):
    if render_names:
      params = [f"{t} {n}" for n, t in self.parameters.items()]
    else:
      params = [str(t) for t in self.parameters.values()]
    if self.variadic:
      params.append("...")
    # The bare () of a parameterless function is a non-prototype declaration - legal but
    # obsolescent since C90 and gone in C23 - so the prototype spelling is used instead
    return "%s %s(%s)" % (self._result_c, self.name, ", ".join(params) if params or self.variadic else "void")

  @property
  def _body_c(self):
    if self.abstract:
      raise ValueError(f"attempt to render definition for abstract function {self}")
    if not hasattr(self, "code"):
      raise ValueError(f"missing body of non-abstract function {self}")
    match self.code:
      case Iterable(): cs = [str(x) for x in self.code]
      case _ if callable(self.code):
        argc = getattr(getattr(self.code, "__code__", None), "co_argcount", None)
        if argc is None:
          try:
            cs = [str(self.code(self))]
          except TypeError:
            cs = [str(self.code())]
        elif argc > 0:
          cs = [str(self.code(self))]
        else:
          cs = [str(self.code())]
      case _: cs = [str(self.code)]
    return str().join(("{", *cs, "}\n"))

  @property
  def definition(self):
    return self._declaration_c(True) + self._body_c

  def __enter__(self):
    return self
  
  def __exit__(self, *args):
    return False

  def body(self, func):
    self.code = func
    return func

  def inline_body(self, func):
    self.inline_code = func
    return func

  def __inline_code(self, obj):
    self.linkage = "inline"
    self.code = obj
    
  inline_code = property(fset=__inline_code)
  
  def __external_code(self, obj):
    self.linkage = "external"
    self.code = obj

  external_code = property(fset=__external_code)
  
  @property
  def external(self):
    return self.linkage == "external"

  @property
  def inline(self):
    return self.linkage == "inline"

  @property
  def declaration(self):
    return self._declaration_c(self.public)
  
  #
  def render_declarations(self, stream, header):
    if self.active:
      super().render_declarations(stream, header)
      if (header and not self.internal) or (not header and self.internal):
        self._render_documentation(stream, header)
        if not header and self.inline:
          self._render_declaration(stream)
          self._render_definition(stream)
        else:
          self._render_declaration(stream)

  #
  def render_definitions(self, stream, header):
    if self.active:
      super().render_definitions(stream, header)
      if self.inline:
        if header and not self.internal:
          self._render_definition(stream)
      else:
        if not header:
          self._render_definition(stream)

  #
  def _render_definition(self, stream):
    if not self.abstract:
      stream.append(self.definition)

  #
  def _render_declaration(self, stream):
    self._render_decorator(stream)
    stream.append(self.declaration)
    stream.append(";\n")

  #
  def _render_decorator(self, stream):
    stream.append(_linkage_spec_c[self.linkage])

  def _render_description(self, stream):
    super()._render_description(stream)
    # The group of the member is addressed by its identifier which is the
    # owning type name - the display name is reserved for the group title.
    # Only the public owners declare a group so the internal ones (the hidden
    # container components) must not reference a group which does not exist
    if self.type and self.type.public:
      stream.append(f"\n@ingroup {self.type.name}\n")
      
      
_linkage_spec_c = {"external": "METAC_EXTERN ", "inline": "METAC_STATIC_INLINE "}


_linkage_code = Code(interface=r"""
  #if defined(_MSC_VER)
    #if !defined(__clang__) && !defined(__INTEL_COMPILER) && !defined(__INTEL_LLVM_COMPILER) && \
        !defined(__POCC__) && !defined(__DMC__) && !defined(__SC__) && \
        !defined(__BORLANDC__) && !defined(__TURBOC__) && !defined(__LCC__) && !defined(__TINYC__)
      #if defined(__cplusplus)
        #define METAC_CXX_MSVC 1
      #else
        #define METAC_CC_MSVC 1
      #endif
      #define METAC_MSVC 1
    #else
      #if defined(__cplusplus)
        #define METAC_CXX_MSVC_COMPAT 1
      #else
        #define METAC_CC_MSVC_COMPAT 1
      #endif
      #define METAC_MSVC_COMPAT 1
    #endif
  #endif

  #if (defined(__STDC_VERSION__) && __STDC_VERSION__ >= 199901L) || \
      (defined(__cplusplus) && __cplusplus >= 201103L) || \
      (defined(_MSC_VER) && _MSC_VER >= 1900) || \
       defined(__POCC__) || defined(__TINYC__) || defined(__BORLANDC__) || \
       defined(__TURBOC__) || defined(__DMC__) || defined(__SC__) || defined(__LCC__) || \
      (!defined(__STRICT_ANSI__) && (defined(__GNUC__) || defined(__clang__)))
    #define METAC_HAS_VSNPRINTF 1
  #endif
  #if defined(METAC_MSVC) && (_MSC_VER < 1900)
    #define METAC_HAS_VSCPRINTF 1
  #endif
  #if defined(METAC_MSVC) && (_MSC_VER >= 1400) && (_MSC_VER < 1900)
    #define METAC_HAS_VSPRINTF_S 1
  #endif

  #ifndef METAC_EXTERN
    #ifdef __cplusplus
      #define METAC_EXTERN extern "C"
    #else
      #define METAC_EXTERN extern
    #endif
  #endif
  #ifndef METAC_STATIC_INLINE
    #if defined(__cplusplus) || (defined(__STDC_VERSION__) && __STDC_VERSION__ >= 199901L) || \
        (defined(__POCC_STDC_VERSION__) && __POCC_STDC_VERSION__ >= 199901L) || defined(__TINYC__)
      #define METAC_STATIC_INLINE static inline
    #elif defined(METAC_MSVC) || defined(__BORLANDC__) || defined(__TURBOC__) || defined(__DMC__) || \
        defined(__SC__) || defined(__WATCOMC__) || defined(__LCC__)
      #define METAC_STATIC_INLINE static __inline
    #elif !defined(__STRICT_ANSI__) && (defined(__GNUC__) || defined(__clang__) || defined(__INTEL_COMPILER) || defined(__INTEL_LLVM_COMPILER) || \
        defined(__POCC__) || defined(__ARMCC_VERSION) || defined(__ARMCOMPILER_VERSION) || defined(__ARMCC_COMPILER_VERSION))
      #define METAC_STATIC_INLINE static inline
    #else
      #define METAC_STATIC_INLINE static
    #endif
  #endif
""")