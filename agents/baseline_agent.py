import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

try:
    from google import genai
    from google.genai import types
    GENAI_AVAILABLE = True
except ImportError:
    GENAI_AVAILABLE = False


def extract_python_code(response_text: str) -> str:
    """Extracts raw python code from markdown code blocks or raw text."""
    pattern = r"```(?:python)?\s*([\s\S]*?)\s*```"
    matches = re.findall(pattern, response_text, re.IGNORECASE)
    if matches:
        # Return the largest python code block found
        return max(matches, key=len).strip()
    return response_text.strip()


class BaselineAgent:
    """Single-Shot LLM Code Generator.
    
    Generates Python code in a single turn without AST validation, 
    sandbox execution feedback, or self-repair loops.
    """

    def __init__(
        self,
        model: str = "gemini-2.5-flash",
        api_key: Optional[str] = None,
        use_mock: bool = False,
        trajectories_dir: str = "trajectories"
    ):
        self.model_name = model
        self.use_mock = use_mock
        self.trajectories_dir = trajectories_dir
        os.makedirs(self.trajectories_dir, exist_ok=True)

        self.api_key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        self.client = None

        if not self.use_mock and self.api_key and GENAI_AVAILABLE:
            try:
                self.client = genai.Client(api_key=self.api_key)
            except Exception as e:
                print(f"[BaselineAgent Warning] Failed to initialize Gemini client: {e}. Falling back to mock mode.")
                self.use_mock = True
        else:
            self.use_mock = True

    def generate_code(self, prompt: str, task: Optional[Dict[str, Any]] = None) -> tuple[str, float]:
        """Queries the LLM (or mock) and returns (generated_code, latency_seconds)."""
        start_time = time.perf_counter()

        if self.use_mock or not self.client:
            # Deterministic mock baseline: returns naive zero-shot implementation
            time.sleep(0.05)
            latency = time.perf_counter() - start_time
            if task and "naive_solution" in task:
                return task["naive_solution"].strip(), latency
            return "# Baseline implementation placeholder\n", latency

        system_instruction = (
            "You are an expert Python software engineer. Write clean, complete, production-ready Python code "
            "satisfying all prompt requirements and constraints. Output ONLY valid Python code inside a ```python ``` block."
        )

        full_prompt = f"{system_instruction}\n\nTASK SPECIFICATION:\n{prompt}\n"

        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=full_prompt,
                config=types.GenerateContentConfig(
                    temperature=0.1,
                )
            )
            raw_text = response.text or ""
            code = extract_python_code(raw_text)
            latency = time.perf_counter() - start_time
            return code, latency
        except Exception as e:
            latency = time.perf_counter() - start_time
            print(f"[BaselineAgent Error] LLM generation failed: {e}. Falling back to naive solution.")
            if task and "naive_solution" in task:
                return task["naive_solution"].strip(), latency
            return f"# Error generating code: {e}\n", latency

    def evaluate_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        """Runs single-shot generation and validates against pytest in a sandbox."""
        task_id = task.get("task_id", "UNKNOWN")
        prompt = task.get("prompt", "")
        test_code = task.get("test_code", "")

        raw_code, latency = self.generate_code(prompt, task=task)

        # 1. AST Validation check
        ast_valid = True
        ast_error = None
        try:
            ast.parse(raw_code)
        except SyntaxError as se:
            ast_valid = False
            ast_error = f"SyntaxError at line {se.lineno}, col {se.offset}: {se.msg}"

        # 2. Pytest Execution in Isolated Sandbox
        pytest_passed = False
        exit_code = -1
        pytest_output = ""

        with tempfile.TemporaryDirectory() as sandbox_dir:
            sol_path = os.path.join(sandbox_dir, "solution.py")
            test_path = os.path.join(sandbox_dir, "test_solution.py")

            with open(sol_path, "w", encoding="utf-8") as sf:
                sf.write(raw_code)
            with open(test_path, "w", encoding="utf-8") as tf:
                tf.write(test_code)

            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "pytest", test_path, "-v", "--tb=short"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    cwd=sandbox_dir
                )
                exit_code = proc.returncode
                pytest_passed = (exit_code == 0)
                pytest_output = proc.stdout + ("\n" + proc.stderr if proc.stderr else "")
            except subprocess.TimeoutExpired:
                pytest_output = "Pytest execution timed out after 15 seconds."
                exit_code = 124
            except Exception as e:
                pytest_output = f"Pytest execution error: {e}"
                exit_code = 1

        trajectory_record = {
            "task_id": task_id,
            "agent": "baseline",
            "model": self.model_name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "final_verdict": "PASS" if pytest_passed else "FAIL",
            "iterations": 1,
            "latency_seconds": round(latency, 4),
            "ast_status": {
                "valid": ast_valid,
                "error": ast_error
            },
            "pytest_status": {
                "passed": pytest_passed,
                "exit_code": exit_code
            },
            "raw_code": raw_code,
            "pytest_trace": pytest_output.strip()
        }

        # Save trajectory log
        traj_file = os.path.join(self.trajectories_dir, f"{task_id}_baseline.json")
        with open(traj_file, "w", encoding="utf-8") as tf:
            json.dump(trajectory_record, tf, indent=2)

        return {
            "task_id": task_id,
            "agent": "baseline",
            "verdict": "PASS" if pytest_passed else "FAIL",
            "passed": pytest_passed,
            "iterations": 1,
            "latency_sec": round(latency, 4),
            "ast_valid": ast_valid,
            "error_trace": pytest_output if not pytest_passed else None,
            "raw_code": raw_code
        }
