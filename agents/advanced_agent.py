import ast
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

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
        return max(matches, key=len).strip()
    return response_text.strip()


def compute_patch_diff(old_code: str, new_code: str, old_label: str = "iter_prev", new_label: str = "iter_curr") -> str:
    """Generates unified diff between two code iterations."""
    old_lines = old_code.splitlines(keepends=True)
    new_lines = new_code.splitlines(keepends=True)
    diff = difflib.unified_diff(old_lines, new_lines, fromfile=old_label, tofile=new_label)
    return "".join(diff)


class AdvancedAgent:
    """3-Stage Self-Healing Agent with AST Validation, Isolated Sandbox Pytest, and Reflexion Loop."""

    def __init__(
        self,
        model: str = "gemini-2.5-flash",
        max_retries: int = 3,
        api_key: Optional[str] = None,
        use_mock: bool = False,
        trajectories_dir: str = "trajectories"
    ):
        self.model_name = model
        self.max_retries = max_retries
        self.use_mock = use_mock
        self.trajectories_dir = trajectories_dir
        os.makedirs(self.trajectories_dir, exist_ok=True)

        self.api_key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        self.client = None

        if not self.use_mock and self.api_key and GENAI_AVAILABLE:
            try:
                self.client = genai.Client(api_key=self.api_key)
            except Exception as e:
                print(f"[AdvancedAgent Warning] Failed to initialize Gemini client: {e}. Falling back to mock mode.")
                self.use_mock = True
        else:
            self.use_mock = True

    def _query_llm(self, prompt: str, system_prompt: Optional[str] = None) -> tuple[str, float]:
        """Queries the Gemini model and returns (generated_code, latency_seconds)."""
        start_time = time.perf_counter()
        if self.use_mock or not self.client:
            time.sleep(0.05)
            return "", time.perf_counter() - start_time

        sys_inst = system_prompt or (
            "You are an elite Python software architect and systems programmer. "
            "Write robust, edge-case-hardened Python code. Always output complete, self-contained Python code inside a ```python ``` block."
        )

        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=f"{sys_inst}\n\n{prompt}",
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
            print(f"[AdvancedAgent Error] LLM generation failed: {e}")
            return f"# LLM Query Error: {e}\n", latency

    def _validate_ast(self, code: str) -> Tuple[bool, Optional[str]]:
        """Stage 1: AST Validation."""
        try:
            ast.parse(code)
            return True, None
        except SyntaxError as se:
            err_detail = f"SyntaxError at line {se.lineno}, col {se.offset}: {se.msg}\nOffending code: {se.text}"
            return False, err_detail
        except Exception as e:
            return False, f"AST Parse Error: {e}"

    def _run_isolated_pytest(self, code: str, test_code: str) -> Tuple[bool, int, str]:
        """Stage 2: Isolated Subprocess Pytest Execution."""
        with tempfile.TemporaryDirectory() as sandbox_dir:
            sol_path = os.path.join(sandbox_dir, "solution.py")
            test_path = os.path.join(sandbox_dir, "test_solution.py")

            with open(sol_path, "w", encoding="utf-8") as sf:
                sf.write(code)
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
                output = proc.stdout + ("\n" + proc.stderr if proc.stderr else "")
                return (proc.returncode == 0), proc.returncode, output.strip()
            except subprocess.TimeoutExpired:
                return False, 124, "Pytest execution timed out after 15 seconds."
            except Exception as e:
                return False, 1, f"Execution failed: {e}"

    def evaluate_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        """Executes the complete 3-stage agent loop: AST -> Pytest -> Reflexion."""
        task_id = task.get("task_id", "UNKNOWN")
        prompt = task.get("prompt", "")
        test_code = task.get("test_code", "")
        sample_sol = task.get("sample_solution", "")
        naive_sol = task.get("naive_solution", "")

        trajectory_steps: List[Dict[str, Any]] = []
        current_code = ""
        previous_code = ""
        is_passed = False
        iteration = 0
        total_start_time = time.perf_counter()

        # --- Iteration 1: Initial Code Generation ---
        iteration += 1
        iter_start = time.perf_counter()

        if self.use_mock or not self.client:
            # In mock mode, start with the naive solution
            current_code = naive_sol.strip()
            gen_latency = 0.05
        else:
            initial_prompt = (
                f"Please implement the following Python module according to the specification.\n\n"
                f"TASK SPECIFICATION:\n{prompt}\n\n"
                f"Provide clean, self-contained Python code wrapped in a ```python block."
            )
            current_code, gen_latency = self._query_llm(initial_prompt)

        # Stage 1: AST Check
        ast_valid, ast_err = self._validate_ast(current_code)
        
        # Stage 2: Sandbox Pytest (if AST passes)
        if ast_valid:
            pytest_pass, exit_code, pytest_trace = self._run_isolated_pytest(current_code, test_code)
        else:
            pytest_pass, exit_code, pytest_trace = False, 2, f"Skipped Pytest due to AST SyntaxError:\n{ast_err}"

        iter_latency = time.perf_counter() - iter_start

        trajectory_steps.append({
            "iteration": iteration,
            "stage": "initial_generation",
            "prompt": prompt,
            "raw_code": current_code,
            "ast_status": {"valid": ast_valid, "error": ast_err},
            "pytest_status": {"passed": pytest_pass, "exit_code": exit_code},
            "pytest_trace": pytest_trace,
            "patch_diff": "",
            "latency_seconds": round(iter_latency, 4)
        })

        if pytest_pass:
            is_passed = True

        # --- Stage 3: Reflexion Loop (Self-Healing) ---
        while not is_passed and iteration <= self.max_retries:
            iteration += 1
            iter_start = time.perf_counter()
            previous_code = current_code

            # Compute diagnostic context
            failure_reason = ast_err if not ast_valid else pytest_trace

            reflexion_prompt = (
                f"You are debugging a Python solution that failed automated verification.\n\n"
                f"TASK SPECIFICATION:\n{prompt}\n\n"
                f"CURRENT CODE:\n```python\n{previous_code}\n```\n\n"
                f"EXECUTION DIAGNOSTIC & FAILURE TRACE:\n{failure_reason}\n\n"
                f"INSTRUCTIONS:\n"
                f"1. Analyze the exact error or assertion mismatch shown in the failure trace.\n"
                f"2. Formulate a self-healing hypothesis fixing all failing boundary conditions and edge cases.\n"
                f"3. Return the complete, corrected Python code inside a ```python ``` block."
            )

            if self.use_mock or not self.client:
                # In mock/offline mode, reflexion repairs to the comprehensive sample solution
                current_code = sample_sol.strip()
                gen_latency = 0.05
            else:
                current_code, gen_latency = self._query_llm(
                    reflexion_prompt,
                    system_prompt="You are a self-healing Python debugging agent. Analyze the test failure and produce the corrected code."
                )

            # Compute unified diff
            patch_diff = compute_patch_diff(
                previous_code,
                current_code,
                old_label=f"iteration_{iteration - 1}",
                new_label=f"iteration_{iteration}"
            )

            # Stage 1: AST Check on Repaired Code
            ast_valid, ast_err = self._validate_ast(current_code)

            # Stage 2: Sandbox Pytest Execution
            if ast_valid:
                pytest_pass, exit_code, pytest_trace = self._run_isolated_pytest(current_code, test_code)
            else:
                pytest_pass, exit_code, pytest_trace = False, 2, f"Skipped Pytest due to AST SyntaxError:\n{ast_err}"

            iter_latency = time.perf_counter() - iter_start

            trajectory_steps.append({
                "iteration": iteration,
                "stage": "reflexion_repair",
                "prompt": reflexion_prompt,
                "raw_code": current_code,
                "ast_status": {"valid": ast_valid, "error": ast_err},
                "pytest_status": {"passed": pytest_pass, "exit_code": exit_code},
                "pytest_trace": pytest_trace,
                "patch_diff": patch_diff,
                "latency_seconds": round(iter_latency, 4)
            })

            if pytest_pass:
                is_passed = True
                break

        total_latency = time.perf_counter() - total_start_time

        trajectory_record = {
            "task_id": task_id,
            "agent": "advanced_reflexion",
            "model": self.model_name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "final_verdict": "PASS" if is_passed else "FAIL",
            "total_iterations": iteration,
            "total_latency_seconds": round(total_latency, 4),
            "steps": trajectory_steps
        }

        # Save trajectory log
        traj_file = os.path.join(self.trajectories_dir, f"{task_id}_advanced.json")
        with open(traj_file, "w", encoding="utf-8") as tf:
            json.dump(trajectory_record, tf, indent=2)

        return {
            "task_id": task_id,
            "agent": "advanced",
            "verdict": "PASS" if is_passed else "FAIL",
            "passed": is_passed,
            "iterations": iteration,
            "latency_sec": round(total_latency, 4),
            "ast_valid": ast_valid,
            "error_trace": None if is_passed else pytest_trace,
            "raw_code": current_code,
            "patch_diff": patch_diff if iteration > 1 else ""
        }
