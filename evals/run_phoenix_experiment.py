import os
import sys
import json
import time
from typing import Dict, Any

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv
load_dotenv()

import metrics
from rag_search import get_kb_context
from llm import call_llm, clean_response_text
from services.eval_service import (
    evaluate_hallucination,
    evaluate_qa_correctness,
    evaluate_style_and_brevity
)

def run_experiment_on_phoenix():
    client = metrics.get_phoenix_client()
    if not client:
        print("Phoenix client not configured.")
        return

    dataset = client.datasets.get_dataset(dataset="Gladkaya-20-Eval-Suite")
    print(f"Loaded dataset: {dataset.name} with {len(dataset)} examples")


    # Define task for the agent
    def gladkaya_agent_task(input: dict) -> str:
        query = input["query"]
        kb_context = get_kb_context(query, "gladkaya", top_n=4)
        history = [{"role": "user", "text": query}]
        raw_res = call_llm(
            api_key=os.getenv("YANDEX_API_KEY", ""),
            folder_id=os.getenv("YANDEX_FOLDER_ID", ""),
            history=history,
            business_type="gladkaya",
            session_id="phoenix_exp_run",
            additional_context=kb_context
        )
        return clean_response_text(str(raw_res))

    # Define Evaluator functions for Phoenix Experiments
    def eval_hallucination_task(output: str, input: dict) -> tuple[float, str, str]:
        query = input["query"]
        kb_context = get_kb_context(query, "gladkaya", top_n=4)
        res = evaluate_hallucination(query, output, kb_context)
        return float(res["score"]), str(res["label"]), str(res["explanation"])

    def eval_qa_correctness_task(output: str, input: dict) -> tuple[float, str, str]:
        query = input["query"]
        kb_context = get_kb_context(query, "gladkaya", top_n=4)
        res = evaluate_qa_correctness(query, output, kb_context)
        return float(res["score"]), str(res["label"]), str(res["explanation"])

    def eval_style_brevity_task(output: str, input: dict) -> tuple[float, str, str]:
        query = input["query"]
        res = evaluate_style_and_brevity(query, output)
        return float(res["score"]), str(res["label"]), str(res["explanation"])

    evaluators_dict = {
        "hallucination": eval_hallucination_task,
        "qa_correctness": eval_qa_correctness_task,
        "style_and_brevity": eval_style_brevity_task
    }

    print("Running Phoenix Experiment on dataset (dry_run=False, limit 5 for fast demo)...", flush=True)
    exp = client.experiments.run_experiment(
        dataset=dataset,
        task=gladkaya_agent_task,
        evaluators=evaluators_dict,
        experiment_name=f"Gladkaya-Prompt-Eval-{time.strftime('%Y%m%d-%H%M')}",
        experiment_description="Evaluation of Gladkaya Agent across 3 LLM-Judge rubrics"
    )
    print("Experiment successfully completed and logged to Phoenix!", flush=True)
    print(f"Experiment URL: {client.experiments.get_experiment_url(experiment=exp)}")

if __name__ == "__main__":
    run_experiment_on_phoenix()
