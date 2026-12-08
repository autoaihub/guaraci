"""Fontes internacionais: INE de Cabo Verde, OMS (GHO), Banco Mundial (WDI) e ONU (ODS)."""

from guaraci.internacional.banco_mundial import BancoMundialWdiDataSource
from guaraci.internacional.ine_cv import IneCvIndicadoresDataSource
from guaraci.internacional.oms_gho import OmsGhoDataSource
from guaraci.internacional.onu_ods import OnuOdsDataSource

__all__ = [
    "BancoMundialWdiDataSource",
    "IneCvIndicadoresDataSource",
    "OmsGhoDataSource",
    "OnuOdsDataSource",
]
