import metac.std as std
from metac.hash import Xor
from metac.range import Range
from metac.memory import Manager
from metac.module import Code
from metac.core import Composite, _StructRenderer, _type, enforced, Coerce, Type, _linkage_code, Parametrizable


#
class _Range(_StructRenderer, Range):

  def __init__(self, iterable, *args, component="range", **kwargs):
    super().__init__(iterable.element, iterable._decorate_component(component, abbreviate=not iterable.public, hidden=not iterable.public), visibility=iterable.visibility, **kwargs)
    self.iterable = iterable
    self.component = component
    iterable.references.add(self)
    self.dependencies.add(iterable)

  # A range is a non-owning cursor whose display name is its own identifier and
  # which belongs to the group of the container it spans
  @property
  def _doxygen_type(self):
    if hasattr(self.iterable, "_doxygen_type"):
      return f"{self.iterable._doxygen_type}::Range"
    return super()._doxygen_type

  def _render_description(self, stream):
    super()._render_description(stream)
    stream.append(f"\n@ingroup {self.iterable.name}\n")
    
  def __setup__(self):
    super().__setup__()
    
    with self.copy as m:
      m.inline_code = lambda m: f"""
        assert(target);
        assert(source);
        *target = *source;
      """

    with self.move as m:
      m.inline_code = lambda m: f"""
        assert(target);
        assert(source);
        *target = *source;
      """


# Root abstract protocol for all containers holding entities of the same type
class Container(Parametrizable, Composite):

  brief = "Abstract container for entities of the same type"

  @enforced
  def __init__(self, name: str, element: Coerce[Type], *args, memory=Manager(), hasher=Xor(), dependencies=(), **kwargs):
    super().__init__(name, *args, dependencies=(*dependencies, std.assert_h, memory, hasher), **kwargs)
    self.element = _type(element)
    self.memory = memory
    self.hasher = hasher
    self.dependencies.add(self.element)

  def __setup__(self):
    super().__setup__()

    self.method("int", "empty", {"target": self}, brief="Check if the container holds no elements",
      description="""
        Reports whether the container holds no elements at all - the protocol operation
        inherited by every container. Equivalent to `size() == 0` and O(1) for every
        container that tracks the element count incrementally.

        @param[in] target the container to check
        @return non-zero if the container holds no elements
      """)
    
    self.method(std.size_t, "size", {"target": self}, brief="Get the number of elements in the container",
      description="""
        Returns the number of elements currently held by the container - the protocol
        operation inherited by every container. O(1) for every container that tracks
        the count incrementally; O(n) for containers that count on demand.

        @param[in] target the container to measure
        @return the number of elements held by the container
      """)
    
    self.method(self.element.view_type, ("find", "view"), {"target": self, "element": self.element}, constraint=lambda: self.element.comparable, brief="Find element (value) and return constant view",
      description="""
        Finds the element (value, not index/key) in the container per the container lookup
        mechanics and returns a constant view pointing to it, or NULL if not found.

        On indexed containers (sequences and maps) this searches stored values, not indices
        or keys — use `view` to look up by index/key.

        @param[in] target the container to search
        @param[in] element the element (value) to look for
        @return constant view of the found element, or NULL if not found
      """)

    with self.method("int", "contains", {"target": self, "element": self.element}, constraint=lambda: self.element.comparable, references=(self.find_view,), brief="Check if the container holds the element (value)",
      description="""
        Looks the element (value, not index/key) up per `find_view` without modifying the
        container. The cost matches `find_view`: expected O(1) for hash-based sets, expected
        O(log n) for tree-based sets, and O(n) linear scan for sequences and maps/multimaps
        (whose keys are indices, not elements).

        On indexed containers (sequences and maps), use `indexed` to test for index/key
        membership.

        @param[in] target the container to search
        @param[in] element the element (value) to look for
        @return non-zero if the container holds an element equal to the given one
      """) as m:
      m.inline_code = lambda m: f"""
        assert(target);
        return {self.find_view(m.target, m.element)} != NULL;
      """

  @property
  def copyable(self):
    return self.element.copyable

  @property
  def hashable(self):
    return self.element.hashable

  @property
  def comparable(self):
    return self.element.comparable


_ceil_power2 = Code(dependencies=(std.size_t, std.limits_h, _linkage_code), definitions="""
  METAC_EXTERN
  size_t _metac_ceil_power2(size_t value);
""", implementation="""
  size_t _metac_ceil_power2(size_t value) {
    /* The shift counts derive from the word width so one straight-line body serves the
       32- and 64-bit targets alike - C90 gives the preprocessor no SIZE_MAX to ask, and
       the largest shift is half the word so no target sees the full-width one. The width
       is a compile-time constant, the counts fold away exactly like the literal ones did */
    const unsigned bits = (unsigned)sizeof(size_t) * CHAR_BIT;
    if(value == 0) return 1;
    --value;
    value |= value >> (bits / 2);
    value |= value >> (bits / 4);
    value |= value >> (bits / 8);
    value |= value >> (bits / 16);
    value |= value >> (bits / 32);
    value |= value >> (bits / 64);
    return ++value;
  }
""")