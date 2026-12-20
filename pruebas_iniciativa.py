# -*- coding: utf-8 -*-
"""Pruebas de diagnóstico y activación del centro de iniciativa."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from iniciativa import Iniciativa


class Gestor:
    def __init__(self, activo=True):
        self._activo = activo

    def activo(self, nombre):
        return self._activo if nombre == "iniciativa" else True


class Bus:
    def __init__(self):
        self.handlers = {}

    def suscribir(self, evento, funcion):
        self.handlers[evento] = funcion


class Asistente:
    def __init__(self, nivel=2, activo=True):
        self.cfg = {"iniciativa_nivel": nivel}
        self.gestor = Gestor(activo)
        self.modos = Mock(actual="normal")
        self.ui = None
        self.notificador = Mock()


class IniciativaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original = Iniciativa.__dict__["_guardar"]
        self.a = Asistente()
        self.i = Iniciativa(self.a)
        self.i.datos_path = Path(self.tmp.name) / "iniciativa.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_nivel_predeterminado_es_proactivo(self):
        self.a.cfg = {}
        self.assertEqual(self.i.nivel, 2)

    def test_estado_detecta_nivel_pasivo(self):
        self.a.cfg["iniciativa_nivel"] = 1
        estado = self.i.estado()
        self.assertIn("Nivel 1", estado["motivo_si_no_actua"])

    def test_estado_detecta_modulo_apagado(self):
        self.a.gestor._activo = False
        self.assertFalse(self.i.estado()["activo"])
        self.assertIn("desactivado", self.i.estado()["motivo_si_no_actua"])

    def test_bus_conectado_y_eventos_contabilizados(self):
        bus = Bus()
        self.i.conectar(bus)
        self.assertTrue(self.i.bus_conectado)
        bus.handlers["app_abierta"]("app_abierta", nombre="chrome")
        self.assertEqual(self.i.eventos_recibidos["app_abierta"], 1)
        self.assertIsNotNone(self.i.ultima_actividad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
