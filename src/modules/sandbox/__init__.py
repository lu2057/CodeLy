"""Modulo sandbox di Codely: analisi AST + esecuzione isolata in WebAssembly.

File del modulo:
    sandbox.py      class Sandbox(ISandbox): l'adattatore usato da lessons
    ast_checker.py  analisi statica: sicurezza e parole chiave obbligatorie
    engine/         il motore WebAssembly (supervisore, worker, backend Wasmtime) + runtimes/

Uso (da src/main.py):
    from src.modules.sandbox.sandbox import Sandbox
    sandbox = Sandbox()
"""
