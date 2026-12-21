import pathlib
from metac.scaffolder import make_template_reader, site_config
import metac.project


reader = make_template_reader(__package__)


class Scaffolder(metac.project.Scaffolder):

  # The meson feature combo spelling of the generation modes
  _regenerate = {"ON": "enabled", "AUTO": "auto", "OFF": "disabled"}

  def __init__(self, resources=None, parameters=None, user_files=None):
    import metac
    metac_dir = pathlib.Path(metac.__file__).resolve().parent.parent.as_posix()

    mode = str(dict(parameters or {}).get("metac_mode", "AUTO")).upper()
    regenerate = self._regenerate.get(mode, "auto")

    super().__init__(
      resources={
        ".metac/meson.site": site_config(),
        "meson.build": reader,
        "meson.options": reader,
        "@project@.code-workspace": reader,
        ".vscode/launch.json": reader,
        ".gitignore": reader,
      } | (resources or {}),
      user_files=user_files,
      parameters=dict(generator="metac.meson.Meson", backend="meson", metac_path=metac_dir) | dict(parameters or {}) | {"metac_mode": mode, "regenerate_default": regenerate}
    )


def generate(directory=".", project=None, upgrade=False, force=False, **kwargs):
  import metac.sample
  return metac.sample.generate(directory=directory, project=project, backend="meson", upgrade=upgrade, force=force, **kwargs)
