"""Séries de clima e qualidade do ar em grade ou estação (ERA5, CHIRPS v3, OpenAQ).

Coleta sob demanda por ponto (latitude e longitude) ou por identificador de estação, fora da
varredura automática. As leituras de Zarr e GeoTIFF usam só HTTP com faixa de bytes; o ERA5 pede o
extra opcional ``pip install guaraci[clima]`` (numcodecs) para descomprimir os blocos.
"""

from guaraci.clima.chirps import ChirpsV3DiarioDataSource, ChirpsV3MensalDataSource
from guaraci.clima.era5 import Era5PontoDataSource
from guaraci.clima.openaq import OpenAqArquivoDataSource

__all__ = [
    "ChirpsV3DiarioDataSource",
    "ChirpsV3MensalDataSource",
    "Era5PontoDataSource",
    "OpenAqArquivoDataSource",
]
