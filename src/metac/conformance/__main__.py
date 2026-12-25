import argparse

from metac.conformance import generate


def main():
  parser = argparse.ArgumentParser(description="Render the compile-only conformance sweep of the catalog: every container family over every element kind")
  parser.add_argument("directory", nargs="?", default="conformance", help="the directory to render the c90/ and c99/ module trees below (default: conformance)")
  arguments = parser.parse_args()
  total, skipped = generate(arguments.directory)
  print(f"{total} types rendered below {arguments.directory!r}")
  for line in skipped:
    print(f"  skipped {line}")


if __name__ == "__main__":
  main()
