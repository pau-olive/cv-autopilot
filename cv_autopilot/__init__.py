"""cv-autopilot: generación de CVs y cartas personalizadas con IA, sin inventar nada.

Reglas de oro del proyecto:
  * NUNCA se inventan empresas, puestos, fechas, titulaciones ni certificaciones.
    La IA solo reordena, reescribe y enfatiza lo que ya existe en data/cv_base.yaml.
  * Las claves de API nunca viven en el código: se leen de variables de entorno
    (o de un .env local que no se sube al repositorio). Ver ai.py.
"""

__version__ = "1.0.0"
