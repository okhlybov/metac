from metac.test import *
from metac.vector import Vector
from metac.chained_hash_set import Set
import metac.core
import metac.std as std


# The floating point primitives carry the total ordering (the NaNs sort last, NaN == NaN,
# -0.0 == +0.0) and the hashing consistent with it - the properties the sorted and the
# hash-addressed containers rest on. The NaNs and the infinities are produced at run time
# off a volatile zero so the tests hold under IEEE arithmetic whatever the compiler folds.
def _suite(name, spelling, suffix, max, min):
  element = metac.core._type(spelling)

  def c(literal):
    # The literal in the floating type of the suite
    return f"{literal}{suffix}"
  zero = c("0.0")
  negative_zero = c("-0.0")
  one = c("1.0")
  minus_one = c("-1.0")

  # The special values as locals of every unit: zero, nan, neg_nan, inf, neg_inf
  specials = f"""
    volatile {spelling} zero = {zero};
    {spelling} nan = zero / zero, neg_nan = (zero / zero) * {minus_one};
    {spelling} inf = {one} / zero, neg_inf = {minus_one} / zero;
  """

  # The extremes come from <float.h> - the suite states the need itself
  x = Type(type := Vector(f"{name}_vector", spelling), dependencies=[std.float_h])
  t = type.variable("t")

  x.setup(f"""
    {t.definition};
    {specials}
    {type.create(t)};
  """)
  x.cleanup(f"""
    {type.destroy(t)};
  """)

  x.unit(f"{element.equal}(): the signed zeros are equal", f"""
    TEST_TRUE( {element.equal("zero", f"({negative_zero})")} );
    TEST_TRUE( {element.compare("zero", f"({negative_zero})")} == 0 );
    TEST_EQUAL( {element.hash("zero")}, {element.hash(f"({negative_zero})")} );
  """)

  x.unit(f"{element.equal}(): a NaN equals every NaN and nothing else", f"""
    TEST_TRUE( {element.equal("nan", "nan")} );
    TEST_TRUE( {element.equal("nan", "neg_nan")} );
    TEST_TRUE( {element.equal("neg_nan", "nan")} );
    TEST_FALSE( {element.equal("nan", "zero")} );
    TEST_FALSE( {element.equal("zero", "nan")} );
    TEST_FALSE( {element.equal("nan", "inf")} );
    TEST_FALSE( {element.equal("nan", "neg_inf")} );
    TEST_EQUAL( {element.hash("nan")}, {element.hash("neg_nan")} );
  """)

  x.unit(f"{element.compare}(): the total ordering sends the NaNs after everything", f"""
    TEST_TRUE( {element.compare("neg_inf", "inf")} < 0 );
    TEST_TRUE( {element.compare("inf", "neg_inf")} > 0 );
    TEST_TRUE( {element.compare("neg_inf", minus_one)} < 0 );
    TEST_TRUE( {element.compare(minus_one, f"({negative_zero})")} < 0 );
    TEST_EQUAL( {element.compare(f"({negative_zero})", "zero")}, 0 );
    TEST_TRUE( {element.compare("zero", one)} < 0 );
    TEST_TRUE( {element.compare(one, "inf")} < 0 );
    TEST_TRUE( {element.compare("inf", "nan")} < 0 );
    TEST_TRUE( {element.compare("nan", "inf")} > 0 );
    TEST_EQUAL( {element.compare("nan", "neg_nan")}, 0 );
    TEST_EQUAL( {element.compare("nan", "nan")}, 0 );
  """)

  x.unit(f"{element.hash}(): the special classes hash apart", f"""
    TEST_EQUAL( {element.hash("zero")}, 0 );
    TEST_TRUE( {element.hash("inf")} != {element.hash("neg_inf")} );
    TEST_TRUE( {element.hash("inf")} != {element.hash("nan")} );
    TEST_TRUE( {element.hash("neg_inf")} != {element.hash("nan")} );
    TEST_TRUE( {element.hash("nan")} != 0 );
    TEST_TRUE( {element.hash("inf")} != 0 );
  """)

  x.unit(f"{element.hash}(): the extremes of the range hash apart from the classes", f"""
    {spelling} tiny, huge;
    tiny = {min};
    huge = {max};
    TEST_TRUE( {element.hash("tiny")} != 0 );
    TEST_TRUE( {element.hash("huge")} != 0 );
    TEST_TRUE( {element.hash("tiny")} != {element.hash("huge")} );
    TEST_TRUE( {element.hash("tiny")} != {element.hash("nan")} );
    TEST_TRUE( {element.hash("huge")} != {element.hash("inf")} );
    TEST_EQUAL( {element.hash("huge")}, {element.hash(f"({max})")} );
    TEST_EQUAL( {element.hash("tiny")}, {element.hash(f"({min})")} );
  """)

  x.unit(f"{element.hash}(): the adjacent integers hash apart", f"""
    int i;
    size_t previous;
    {spelling} v;
    v = -1000.0;
    previous = {element.hash("v")};
    for(i = -999; i <= 1000; ++i) {{
      v = ({spelling})i;
      TEST_TRUE( {element.hash("v")} != previous );
      previous = {element.hash("v")};
    }}
  """)

  if name == "float":
    twin = metac.core._type("double")
    x.unit("hash(): a float and its double twin hash alike", f"""
      int i;
      float v;
      for(i = 0; i <= 1000; ++i) {{
        v = (float)i / 7.0f;
        TEST_EQUAL( {element.hash("v")}, {twin.hash("(double)v")} );
      }}
    """)

  x.unit(f"{type.sort}(): the NaNs sort after the infinities and the finite values", f"""
    {type.push(t, c("3.0"))};
    {type.push(t, "nan")};
    {type.push(t, minus_one)};
    {type.push(t, "inf")};
    {type.push(t, negative_zero)};
    {type.push(t, "neg_inf")};
    {type.push(t, "neg_nan")};
    TEST_FALSE( {type.sorted(t)} );
    {type.sort(t)};
    TEST_TRUE( {type.sorted(t)} );
    TEST_EQUAL( {type.size(t)}, 7 );
    TEST_TRUE( {element.equal(type.get(t, "0"), "neg_inf")} );
    TEST_TRUE( {element.equal(type.get(t, "1"), minus_one)} );
    TEST_TRUE( {element.equal(type.get(t, "2"), "zero")} );
    TEST_TRUE( {element.equal(type.get(t, "3"), c("3.0"))} );
    TEST_TRUE( {element.equal(type.get(t, "4"), "inf")} );
    TEST_TRUE( {element.equal(type.get(t, "5"), "nan")} );
    TEST_TRUE( {element.equal(type.get(t, "6"), "neg_nan")} );
  """)

  s = Type(set := Set(f"{name}_hash_set", spelling), dependencies=[std.float_h])
  u = set.variable("s")

  s.setup(f"""
    {u.definition};
    {specials}
    {set.create(u)};
  """)
  s.cleanup(f"""
    {set.destroy(u)};
  """)

  s.unit(f"{set.put}(): the equal floating point keys collapse", f"""
    TEST_TRUE( {set.put(u, "zero")} );
    TEST_FALSE( {set.put(u, f"({negative_zero})")} );
    TEST_EQUAL( {set.size(u)}, 1 );
    TEST_TRUE( {set.put(u, "nan")} );
    TEST_FALSE( {set.put(u, "neg_nan")} );
    TEST_EQUAL( {set.size(u)}, 2 );
    TEST_TRUE( {set.put(u, "inf")} );
    TEST_TRUE( {set.put(u, "neg_inf")} );
    TEST_EQUAL( {set.size(u)}, 4 );
    TEST_TRUE( {set.contains(u, "nan")} );
    TEST_TRUE( {set.contains(u, "neg_nan")} );
    TEST_TRUE( {set.contains(u, f"({negative_zero})")} );
    TEST_FALSE( {set.contains(u, one)} );
  """)

  s.unit(f"{set.remove}(): a NaN key is found and removed by another NaN", f"""
    TEST_TRUE( {set.put(u, "nan")} );
    TEST_TRUE( {set.put(u, one)} );
    TEST_TRUE( {set.remove(u, "neg_nan")} );
    TEST_EQUAL( {set.size(u)}, 1 );
    TEST_FALSE( {set.contains(u, "nan")} );
    TEST_TRUE( {set.contains(u, one)} );
  """)


_suite("float", "float", "f", "FLT_MAX", "FLT_MIN")
_suite("double", "double", "", "DBL_MAX", "DBL_MIN")
_suite("long_double", "long double", "L", "LDBL_MAX", "LDBL_MIN")
