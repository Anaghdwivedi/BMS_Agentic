"""
LangGraph Runner — Phase 14
===========================
Location: run_graph_eval.py

Main entry point to execute the evaluation subgraph (Stages 9-13).
Handles initialization from DB and LangGraph execution.
"""
import argparse
import sys
from app.graph.workflow import evaluation_app
from app.core.database import db
from app.core.logger import get_logger

logger = get_logger(__name__)

def main():
    parser = argparse.ArgumentParser(description="OOUMPH BMS — LangGraph Evaluation Subgraph")
    parser.add_argument("--tender-id", required=True, help="Tender ID to evaluate")
    parser.add_argument("--thread-id", default="default-thread", help="Thread ID for checkpointer")
    args = parser.parse_args()

    tender_id = args.tender_id
    thread_id = args.thread_id

    print(f"\n{ '═'*62 }")
    print(f"  🕸️   LANGGRAPH EVALUATION SUBGRAPH — Stages 9-13")
    print(f"{ '═'*62 }\n")

    # 1. Initialize State from DB
    # We load standard info to bootstrap the graph state.
    state_input = {
        "tender_id": tender_id,
        "messages": [f"Graph execution started for {tender_id}"],
        "errors": []
    }

    # 2. Config for Checkpointer
    config = {"configurable": {"thread_id": thread_id}}

    try:
        # 3. Stream through the graph
        # This will execute nodes one by one.
        # If a stage calls prompt_approval, it will block here until approved.
        for event in evaluation_app.stream(state_input, config=config, stream_mode="values"):
            current_node = event.get("current_node", "initializing")
            # print(f"ℹ   Node Completed: {current_node}")
            pass

        # 4. Final Result
        final_state = evaluation_app.get_state(config).values
        print(f"\n{ '─'*62 }")
        print(f"  🏁 LANGGRAPH EVALUATION COMPLETE")
        print(f"  Status: {final_state.get('award_decision', 'N/A')}")
        print(f"  Final Score: {final_state.get('final_qcbs_score', 0.0)}/100")
        print(f"{ '─'*62 }\n")

    except KeyboardInterrupt:
        print("\n\n⚠️   Execution interrupted by user. State saved to graph_state.db.")
    except Exception as e:
        logger.error(f"Graph Error: {e}")
        print(f"\n❌ Error during graph execution: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
