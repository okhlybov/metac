import pathlib
from metac.scaffolder import make_template_reader, site_config
import metac.project


reader = make_template_reader(__package__)


class Scaffolder(metac.project.Scaffolder):

  # The SConstruct variable spelling of the generation modes
  _modes = {"ON": "on", "AUTO": "auto", "OFF": "off"}

  def __init__(self, resources=None, parameters=None, user_files=None):
    import metac
    metac_dir = pathlib.Path(metac.__file__).resolve().parent.parent.as_posix()

    mode = str(dict(parameters or {}).get("metac_mode", "AUTO")).upper()

    super().__init__(
      resources={
        ".metac/scons.site": site_config(),
        "site_scons/site_tools/metac.py": reader,
        "SConstruct": reader,
        "@project@.code-workspace": reader,
        ".vscode/launch.json": reader,
        ".vscode/tasks.json": reader,
        ".gitignore": reader,
      } | (resources or {}),
      user_files=user_files,
      parameters=dict(generator="metac.scons.SCons", backend="scons", metac_path=metac_dir) | dict(parameters or {}) | {"metac_mode": self._modes.get(mode, "auto")}
    )


def generate(directory=".", project=None, upgrade=False, force=False, **kwargs):
  import metac.sample
  return metac.sample.generate(directory=directory, project=project, backend="scons", upgrade=upgrade, force=force, **kwargs)
