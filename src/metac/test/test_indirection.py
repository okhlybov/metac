import metac.core
import metac.test # Sets the snake_case decoration for the whole suite
from metac.core import Indirection, _type
from metac.string import String
from metac.vector import Vector


# The const qualification of a pointer chain is spelled at the level it applies to. The C
# declarator syntax keeps "a pointer to a const pointer" (char* const*) apart from "a
# pointer to a const pointee" (const char**): a plain const prefixing of the spelling
# yields the latter where the former is meant - an incompatible type the compilers reject
# as a constraint violation - and for the already const bases it repeats the qualifier,
# which C90 and C99 alike make undefined behaviour.
spellings = (
  ("const int*", Indirection("int", constant=True)),                # a pointer to a const int
  ("int*", Indirection("int")),                                      # a pointer to an int
  ("int**", Indirection("int", indirection=2)),                      # a pointer to a pointer to int
  ("const int**", Indirection("int", indirection=2, constant=True)), # a pointer to a pointer to const int
  ("const char*", Indirection("char", constant=True)),               # a pointer to a const char
  ("const char**", Indirection("const char*")),                      # a pointer to a const char* object
  ("const char* const*", Indirection("const char*", constant=True)), # a pointer to a const (const char*)
  ("char* const*", Indirection("char*", constant=True)),             # a pointer to a const (char*)
  ("const char * const*", Indirection("const char *", constant=True)), # the spaced spelling of the base
  ("char** const*", Indirection("char**", constant=True)),           # a pointer to a const (char**)
  ("char** const*", Indirection(Indirection("char*"), constant=True)), # ditto, over the collapsed indirection
  ("char***", Indirection(Indirection("char*"))),                    # a pointer to a (char*)
  ("const unsigned int", Indirection("unsigned", indirection=0, constant=True)), # the bare qualified base (the catalog spells it in full)
  ("const some_struct*", Indirection("some_struct", constant=True)), # a pointer to a const struct
)
for spelling, type in spellings:
  assert str(type) == spelling, f"{spelling} is spelled {type}"
assert Indirection("int", constant=True).constant and not Indirection("int").constant


# The bare pointer bases keep a single qualifier whatever the route - the old prefixing
# guard used to drop the qualifier entirely for the const ones
assert str(_type("const char*").view_type) == "const char* const*"
assert str(_type("char*").view_type) == "char* const*"
assert str(_type("int*").view_type) == "int* const*"
assert str(_type("int").view_type) == "const int*"
assert str(_type("const char*").in_type) == "const char*"
assert str(_type("char*").in_type) == "char*"
assert str(_type("int*").out_type) == "int**"   # a slot for an int*
assert str(_type("char*").out_type) == "char**"  # a slot for a char*


# The pointer-backed types (the strings and the references) keep their documented face:
# a view of such a type is the pointer itself with const data, no extra indirection
cstring = String("indirection_cstring")
assert (str(cstring), str(cstring.view_type), str(cstring.in_type), str(cstring.out_type)) == ("char*", "const char*", "const char*", "char**")
assert (str(cstring.constness(False)), str(cstring.constness(True))) == ("char*", "const char*")
# ...and a variable is never declared const
assert Indirection("int", constant=True).variable("v").definition == "int* v = 0"
assert Indirection("char*", constant=True).variable("v").definition == "char** v = 0"
assert Indirection("char*", constant=True).constness(False).variable("v").definition == "char** v = 0"


# The container API over a pointer element exposes the properly spelled views while the
# elements keep crossing the API boundary as the plain pointers they are
for spelling, suffix, view, passed in (
  ("char*", "string", "char* const*", "char*"),
  ("const char*", "raw_cstring", "const char* const*", "const char*"),
  ("int*", "intp", "int* const*", "int*"),
):
  vector = Vector(f"indirection_{suffix}_vector", spelling)
  assert str(vector.view("vector", "0").type) == view, (spelling, str(vector.view("vector", "0").type))
  assert str(vector.get("vector", "0").type) == spelling, (spelling, str(vector.get("vector", "0").type))
  assert str(vector.push.parameters["element"]) == passed, (spelling, str(vector.push.parameters["element"]))
