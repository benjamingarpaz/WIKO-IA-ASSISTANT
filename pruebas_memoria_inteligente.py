# -*- coding: utf-8 -*-
"""Pruebas aisladas de memoria inteligente: python pruebas_memoria_inteligente.py"""
import tempfile
import unittest
from pathlib import Path
from memoria_inteligente import MemoriaInteligente


class MemoriaInteligenteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mem = MemoriaInteligente(Path(self.tmp.name) / "memoria.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def test_busqueda_y_proyecto(self):
        self.mem.guardar("El proyecto Wiko utiliza Gemini y Ollama", tipo="proyecto", proyecto="Wiko")
        r = self.mem.buscar("modelos inteligencia artificial proyecto Wiko")
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["proyecto"], "Wiko")

    def test_deduplicacion(self):
        a = self.mem.guardar("Prefiero respuestas breves", tipo="personal")
        b = self.mem.guardar("Prefiero respuestas breves", tipo="personal")
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(b["frecuencia"], 2)

    def test_filtro_credenciales(self):
        with self.assertRaises(ValueError):
            self.mem.guardar("Mi api_key = ABCDEFGHIJKLMNOP")

    def test_interaccion_corta_omitida(self):
        self.assertIsNone(self.mem.observar_interaccion("hola"))
        self.assertEqual(self.mem.estadisticas()["total"], 0)

    def test_caducidad_archiva(self):
        self.mem.guardar("Recordatorio temporal", caduca_dias=1)
        with self.mem._conexion() as con:
            con.execute("UPDATE recuerdos SET caduca='2000-01-01T00:00:00'")
        self.assertEqual(self.mem.consolidar()["archivados"], 1)
        self.assertEqual(self.mem.estadisticas()["activos"], 0)

    def test_editar_borrar(self):
        r = self.mem.guardar("Trabajo en un proyecto", tipo="proyecto")
        self.assertIn("Wiko", self.mem.editar(r["id"], texto="Trabajo en Wiko")["texto"])
        self.assertTrue(self.mem.borrar(r["id"]))
        self.assertEqual(self.mem.estadisticas()["total"], 0)

    def test_limite_contexto(self):
        self.mem.guardar("Proyecto de asistente personal con agentes y memoria", tipo="proyecto")
        self.assertLessEqual(len(self.mem.contexto("asistente personal agentes memoria", max_caracteres=40)), 40)


if __name__ == "__main__":
    unittest.main(verbosity=2)
