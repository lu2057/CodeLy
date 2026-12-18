"""Modulo sandbox di Codely: analisi AST + esecuzione isolata in WebAssembly.

Nel repo del progetto questa cartella diventa ``src/modules/sandbox``.

File del modulo:
    sandbox.py      class Sandbox(ISandbox): l'adattatore usato da lessons
    ast_checker.py  analisi statica: sicurezza e parole chiave obbligatorie
    engine/         il motore WebAssembly (supervisore, worker, backend Wasmtime) + runtimes/
    test/           test con pytest + esempio.py (prova manuale)
    README.md       documentazione del modulo

Uso (da src/main.py):
    from src.modules.sandbox.sandbox import Sandbox
    sandbox = Sandbox()
"""
