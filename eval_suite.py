#!/usr/bin/env python3
"""
micro1 Agent Reliability & Reflexion Benchmark CLI Harness
Comparative evaluation between Zero-Shot Baseline and 3-Stage Reflexion Agent.
"""
import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.text import Text
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False

try:
    from tabulate import tabulate
    TABULATE_AVAILABLE = True
except ImportError:
    TABULATE_AVAILABLE = False

from agents.baseline_agent import BaselineAgent
from agents.advanced_agent import AdvancedAgent


def load_dataset(dataset_path: str = "datasets/test_cases.json") -> List[Dict[str, Any]]:
    if not os.path.exists(dataset_path):
        print(f"Error: Dataset file not found at '{dataset_path}'")
        sys.exit(1)
    with open(dataset_path, "r", encoding="utf-8") as f:
        return json.load(f)


def format_verdict_rich(verdict: str) -> Text:
    if verdict == "PASS":
        return Text("✓ PASS", style="bold green")
    elif verdict == "FAIL":
        return Text("✗ FAIL", style="bold red")
    return Text("- N/A", style="dim")


def run_benchmark(
    tasks: List[Dict[str, Any]],
    mode: str = "all",
    model: str = "gemini-2.5-flash",
    max_retries: int = 3,
    use_mock: bool = False,
    verbose: bool = False
) -> Dict[str, Any]:
    console = Console() if RICH_AVAILABLE else None

    baseline_agent = None
    advanced_agent = None

    if mode in ("baseline", "all"):
        baseline_agent = BaselineAgent(model=model, use_mock=use_mock)
    if mode in ("advanced", "all"):
        advanced_agent = AdvancedAgent(model=model, max_retries=max_retries, use_mock=use_mock)

    results: List[Dict[str, Any]] = []

    header_text = f"micro1 Agent Reliability & Reflexion Benchmark | Model: {model} | Mode: {mode.upper()}"
    if console:
        console.print(Panel.fit(f"[bold cyan]{header_text}[/bold cyan]", border_style="cyan"))
    else:
        print("=" * len(header_text))
        print(header_text)
        print("=" * len(header_text))

    for idx, task in enumerate(tasks, 1):
        task_id = task.get("task_id", f"TASK-{idx:02d}")
        title = task.get("title", "Untitled")
        difficulty = task.get("difficulty", "Medium")

        if console:
            console.print(f"[bold yellow]Evaluating [{idx}/{len(tasks)}][/bold yellow] [bold white]{task_id}[/bold white]: {title} ([cyan]{difficulty}[/cyan])...")
        else:
            print(f"Evaluating [{idx}/{len(tasks)}] {task_id}: {title} ({difficulty})...")

        b_res = None
        a_res = None

        if baseline_agent:
            b_res = baseline_agent.evaluate_task(task)
            if verbose and not b_res["passed"]:
                print(f"  [Baseline Failure]: {b_res.get('error_trace', 'Error')[:200]}...")

        if advanced_agent:
            a_res = advanced_agent.evaluate_task(task)
            if verbose:
                print(f"  [Advanced Result]: {a_res['verdict']} in {a_res['iterations']} iterations ({a_res['latency_sec']}s)")

        record = {
            "task_id": task_id,
            "title": title,
            "difficulty": difficulty,
            "domain": task.get("domain", "General"),
            "baseline": b_res,
            "advanced": a_res
        }
        results.append(record)

    return compile_metrics(results, mode, model)


def compile_metrics(results: List[Dict[str, Any]], mode: str, model: str) -> Dict[str, Any]:
    total_tasks = len(results)
    baseline_passes = sum(1 for r in results if r["baseline"] and r["baseline"]["passed"])
    advanced_passes = sum(1 for r in results if r["advanced"] and r["advanced"]["passed"])

    baseline_acc = (baseline_passes / total_tasks * 100) if total_tasks and mode in ("baseline", "all") else 0.0
    advanced_acc = (advanced_passes / total_tasks * 100) if total_tasks and mode in ("advanced", "all") else 0.0

    # Reflexion efficiency metrics
    healed_count = 0
    iter_distribution = {1: 0, 2: 0, 3: 0, 4: 0, "failed": 0}
    total_repair_iterations = 0
    adv_latencies = []
    base_latencies = []

    for r in results:
        if r["baseline"]:
            base_latencies.append(r["baseline"]["latency_sec"])
        if r["advanced"]:
            adv = r["advanced"]
            adv_latencies.append(adv["latency_sec"])
            if adv["passed"]:
                iters = adv["iterations"]
                iter_distribution[iters] = iter_distribution.get(iters, 0) + 1
                total_repair_iterations += iters
                if r["baseline"] and not r["baseline"]["passed"]:
                    healed_count += 1
            else:
                iter_distribution["failed"] += 1

    baseline_failures = total_tasks - baseline_passes
    healing_rate = (healed_count / baseline_failures * 100) if baseline_failures > 0 else 0.0
    avg_repair_iters = (total_repair_iterations / advanced_passes) if advanced_passes > 0 else 0.0

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "mode": mode,
        "total_tasks": total_tasks,
        "baseline_accuracy_pct": round(baseline_acc, 2),
        "advanced_accuracy_pct": round(advanced_acc, 2),
        "accuracy_delta_pct": round(advanced_acc - baseline_acc, 2),
        "self_healed_count": healed_count,
        "healing_recovery_rate_pct": round(healing_rate, 2),
        "avg_repair_iterations": round(avg_repair_iters, 2),
        "iteration_distribution": iter_distribution,
        "avg_baseline_latency_sec": round(sum(base_latencies) / len(base_latencies), 3) if base_latencies else 0.0,
        "avg_advanced_latency_sec": round(sum(adv_latencies) / len(adv_latencies), 3) if adv_latencies else 0.0,
        "task_results": results
    }


def display_results_rich(metrics: Dict[str, Any]):
    console = Console()
    tasks = metrics["task_results"]

    table = Table(
        title="micro1 Benchmark Scorecard: Zero-Shot Baseline vs 3-Stage Advanced Reflexion Agent",
        title_style="bold magenta",
        header_style="bold cyan",
        show_lines=True
    )

    table.add_column("Task ID", style="bold white", justify="center", no_wrap=True)
    table.add_column("Problem Title", style="white")
    table.add_column("Difficulty", style="yellow", justify="center", no_wrap=True)
    table.add_column("Baseline Verdict", justify="center", no_wrap=True)
    table.add_column("Advanced Verdict", justify="center", no_wrap=True)
    table.add_column("Repair Iters", justify="center", no_wrap=True)
    table.add_column("Latency (Base / Adv)", justify="right", no_wrap=True)

    for r in tasks:
        t_id = r["task_id"]
        title = r["title"]
        diff = r["difficulty"]
        
        b_verdict = format_verdict_rich(r["baseline"]["verdict"]) if r["baseline"] else Text("-", style="dim")
        a_verdict = format_verdict_rich(r["advanced"]["verdict"]) if r["advanced"] else Text("-", style="dim")
        
        iters = str(r["advanced"]["iterations"]) if r["advanced"] else "-"
        
        b_lat = f"{r['baseline']['latency_sec']:.2f}s" if r["baseline"] else "-"
        a_lat = f"{r['advanced']['latency_sec']:.2f}s" if r["advanced"] else "-"
        lat_str = f"{b_lat} / {a_lat}"

        table.add_row(t_id, title, diff, b_verdict, a_verdict, iters, lat_str)

    console.print()
    console.print(table)
    console.print()

    # Aggregate scorecard panel
    summary_text = (
        f"[bold]Total Benchmark Tasks:[/bold] {metrics['total_tasks']}\n"
        f"[bold]Zero-Shot Baseline Accuracy:[/bold] [bold red]{metrics['baseline_accuracy_pct']}%[/bold red]\n"
        f"[bold]3-Stage Advanced Agent Accuracy:[/bold] [bold green]{metrics['advanced_accuracy_pct']}%[/bold green] "
        f"([bold cyan]+{metrics['accuracy_delta_pct']}% improvement[/bold cyan])\n"
        f"[bold]Self-Healing Recovery Rate:[/bold] [bold green]{metrics['healing_recovery_rate_pct']}%[/bold green] "
        f"({metrics['self_healed_count']} edge-case failures repaired)\n"
        f"[bold]Mean Iterations to Resolution:[/bold] {metrics['avg_repair_iterations']}\n"
        f"[bold]Iteration Resolution Distribution:[/bold] "
        f"Iter 1: {metrics['iteration_distribution'].get(1, 0)} | "
        f"Iter 2: {metrics['iteration_distribution'].get(2, 0)} | "
        f"Iter 3: {metrics['iteration_distribution'].get(3, 0)} | "
        f"Failed: {metrics['iteration_distribution'].get('failed', 0)}\n"
        f"[bold]Avg Latency:[/bold] Baseline {metrics['avg_baseline_latency_sec']}s | Advanced {metrics['avg_advanced_latency_sec']}s"
    )

    console.print(Panel(summary_text, title="[bold green]Executive Benchmark Summary[/bold green]", border_style="green"))


def display_results_tabulate(metrics: Dict[str, Any]):
    tasks = metrics["task_results"]
    rows = []
    for r in tasks:
        t_id = r["task_id"]
        title = r["title"][:32]
        diff = r["difficulty"]
        b_v = r["baseline"]["verdict"] if r["baseline"] else "-"
        a_v = r["advanced"]["verdict"] if r["advanced"] else "-"
        iters = r["advanced"]["iterations"] if r["advanced"] else "-"
        b_lat = f"{r['baseline']['latency_sec']:.2f}s" if r["baseline"] else "-"
        a_lat = f"{r['advanced']['latency_sec']:.2f}s" if r["advanced"] else "-"
        rows.append([t_id, title, diff, b_v, a_v, iters, f"{b_lat} / {a_lat}"])

    headers = ["Task ID", "Title", "Difficulty", "Baseline", "Advanced", "Iters", "Latency (B/A)"]
    print("\n" + tabulate(rows, headers=headers, tablefmt="grid"))
    print("\n--- AGGREGATE METRICS ---")
    print(f"Total Tasks: {metrics['total_tasks']}")
    print(f"Baseline Accuracy: {metrics['baseline_accuracy_pct']}%")
    print(f"Advanced Accuracy: {metrics['advanced_accuracy_pct']}% (+{metrics['accuracy_delta_pct']}%)")
    print(f"Self-Healing Recovery Rate: {metrics['healing_recovery_rate_pct']}%")
    print(f"Mean Iterations: {metrics['avg_repair_iterations']}")


def export_csv(metrics: Dict[str, Any], filepath: str):
    tasks = metrics["task_results"]
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Task ID", "Problem Title", "Difficulty", "Domain", "Baseline Verdict", "Advanced Verdict", "Repair Iterations", "Baseline Latency (s)", "Advanced Latency (s)"])
        for r in tasks:
            writer.writerow([
                r["task_id"],
                r["title"],
                r["difficulty"],
                r["domain"],
                r["baseline"]["verdict"] if r["baseline"] else "N/A",
                r["advanced"]["verdict"] if r["advanced"] else "N/A",
                r["advanced"]["iterations"] if r["advanced"] else "N/A",
                r["baseline"]["latency_sec"] if r["baseline"] else "N/A",
                r["advanced"]["latency_sec"] if r["advanced"] else "N/A"
            ])
    print(f"[Export] CSV scorecard written to: {filepath}")


def main():
    parser = argparse.ArgumentParser(description="micro1 Agent Reliability & Reflexion Benchmark Evaluator")
    parser.add_argument("--agent", choices=["baseline", "advanced", "all"], default="all", help="Agent variant to evaluate")
    parser.add_argument("--baseline", action="store_true", help="Run only baseline agent")
    parser.add_argument("--advanced", action="store_true", help="Run only advanced agent")
    parser.add_argument("--all", action="store_true", help="Run both baseline and advanced agents")
    parser.add_argument("--tasks", type=str, default="all", help="Comma-separated task IDs to evaluate (e.g. TASK-01,TASK-02) or 'all'")
    parser.add_argument("--dataset", type=str, default="datasets/test_cases.json", help="Path to test cases dataset")
    parser.add_argument("--model", type=str, default="gemini-2.5-flash", help="Gemini LLM model identifier")
    parser.add_argument("--retries", type=int, default=3, help="Max reflexion retries for advanced agent")
    parser.add_argument("--mock", action="store_true", help="Run deterministic mock benchmark simulation")
    parser.add_argument("--output", type=str, default=None, help="Filepath to export summary JSON metrics")
    parser.add_argument("--csv", type=str, default=None, help="Filepath to export CSV scorecard")
    parser.add_argument("--verbose", action="store_true", help="Print verbose test execution and failure traces")

    args = parser.parse_args()

    mode = args.agent
    if args.baseline:
        mode = "baseline"
    elif args.advanced:
        mode = "advanced"
    elif args.all:
        mode = "all"

    all_tasks = load_dataset(args.dataset)
    if args.tasks.lower() != "all":
        selected_ids = {t.strip().upper() for t in args.tasks.split(",")}
        tasks = [t for t in all_tasks if t["task_id"].upper() in selected_ids]
        if not tasks:
            print(f"Error: None of the selected task IDs {selected_ids} were found in the dataset.")
            sys.exit(1)
    else:
        tasks = all_tasks

    metrics = run_benchmark(
        tasks=tasks,
        mode=mode,
        model=args.model,
        max_retries=args.retries,
        use_mock=args.mock,
        verbose=args.verbose
    )

    if RICH_AVAILABLE:
        display_results_rich(metrics)
    elif TABULATE_AVAILABLE:
        display_results_tabulate(metrics)
    else:
        print(json.dumps(metrics, indent=2))

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(metrics, f, indent=2)
        print(f"\n[Export] Detailed benchmark metrics exported to: {args.output}")

    if args.csv:
        export_csv(metrics, args.csv)


if __name__ == "__main__":
    main()
