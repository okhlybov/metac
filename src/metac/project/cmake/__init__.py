import pathlib
from metac.scaffolder import make_template_reader, site_config
import metac.project


reader = make_template_reader(__package__)


class Scaffolder(metac.project.Scaffolder):

  def __init__(self, resources=None, parameters=None, user_files=None):
    import metac
    metac_dir = pathlib.Path(metac.__file__).resolve().parent.parent.as_posix()

    super().__init__(
      resources={
        ".metac/cmake.site": site_config(cmake=True),
        "cmake/MetaC.cmake": reader,
        "CMakeLists.txt": reader,
        "CMakePresets.json": reader,
        "@project@.code-workspace": reader,
        ".vscode/launch.json": reader,
        ".gitignore": reader,
      } | (resources or {}),
      user_files=user_files,
      parameters=dict(generator="metac.cmake.CMake", backend="cmake", metac_path=metac_dir) | dict(parameters or {}) | {"metac_mode": str(dict(parameters or {}).get("metac_mode", "AUTO")).upper()}
    )


def generate(directory=".", project=None, upgrade=False, force=False, **kwargs):
  import metac.sample
  return metac.sample.generate(directory=directory, project=project, backend="cmake", upgrade=upgrade, force=force, **kwargs)
