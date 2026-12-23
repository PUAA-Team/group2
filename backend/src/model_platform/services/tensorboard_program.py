"""Standalone official TensorBoard in a child process; no platform credentials."""
from pathlib import Path
import sys
from urllib.parse import urlsplit


def main():
    from tensorboard import program
    from tensorboard.plugins.core.core_plugin import CorePluginLoader
    from tensorboard.plugins.metrics.metrics_plugin import MetricsPlugin
    from tensorboard.plugins.scalar.scalars_plugin import ScalarsPlugin
    from tensorboard.plugins.histogram.histograms_plugin import HistogramsPlugin
    from tensorboard.plugins.distribution.distributions_plugin import DistributionsPlugin
    from tensorboard.plugins.hparams.hparams_plugin import HParamsPlugin
    from tensorboard.plugins.image.images_plugin import ImagesPlugin

    # No externally installed plugins, profile redirects or write/upload tools.
    tb = program.TensorBoard(plugins=[
        CorePluginLoader(include_debug_info=False), MetricsPlugin,
        ScalarsPlugin, DistributionsPlugin, HistogramsPlugin, ImagesPlugin, HParamsPlugin,
    ])
    prefix = sys.argv[1]  # server-generated from DB IDs only
    tb.configure(argv=["tensorboard", "--logdir", "runs", "--host", "127.0.0.1",
                       "--port", "0", "--path_prefix", prefix, "--load_fast=false",
                       "--reload_interval", "5", "--window_title", "TensorBoard · 训练指标"])
    url = urlsplit(tb.launch())
    if url.hostname != "127.0.0.1" or not url.port:
        raise RuntimeError("TensorBoard must listen on loopback")
    Path("port.tmp").write_text(str(url.port), encoding="ascii")
    Path("port.tmp").replace("port")
    # On parent shutdown/crash stdin closes. No orphan long-lived reader.
    sys.stdin.buffer.read()


if __name__ == "__main__":
    main()
