# ── Stage Names ───────────────────────────────────────────────────────────────
STAGE_1  = "tender_understanding"
STAGE_2  = "initial_pre_bid_query_generation"
STAGE_3  = "pre_bid_meeting"
STAGE_4  = "post_meeting_query_refinement"
STAGE_5  = "corrigendum_tracking"
STAGE_6  = "bid_preparation_planning"
STAGE_7  = "bid_document_drafting"
STAGE_8  = "eligibility_validation"
STAGE_9  = "technical_evaluation"
STAGE_10 = "financial_evaluation"
STAGE_11 = "decision_engine"
STAGE_12 = "reflection_and_guardrails"
STAGE_13 = "final_output_and_reporting"

STAGE_NAMES = {
    1: STAGE_1,   2: STAGE_2,   3: STAGE_3,   4: STAGE_4,
    5: STAGE_5,   6: STAGE_6,   7: STAGE_7,   8: STAGE_8,
    9: STAGE_9,  10: STAGE_10, 11: STAGE_11, 12: STAGE_12,
    13: STAGE_13,
}

# ── Agent Names ────────────────────────────────────────────────────────────────
AGENT_DOCUMENT    = "DocumentAgent"
AGENT_QUERY       = "QueryAgent"
AGENT_MEETING     = "MeetingAgent"
AGENT_POST_QUERY  = "PostQueryAgent"
AGENT_CORRIGENDUM = "CorrigendumAgent"
AGENT_PLANNER     = "PlannerAgent"
AGENT_BID_PREP    = "BidPreparationAgent"
AGENT_EXECUTOR    = "ExecutorAgent"
AGENT_VALIDATION  = "ValidationAgent"
AGENT_SCORING     = "ScoringAgent"       # Reused: Stage 10 + 11
AGENT_DECISION    = "DecisionAgent"
AGENT_REFLECTION  = "ReflectionAgent"
AGENT_REPORT      = "ReportAgent"
AGENT_COMPANY     = "CompanyAgent"       # Phase 1.5


# ── Pipeline Status ────────────────────────────────────────────────────────────
STATUS_PENDING   = "PENDING"
STATUS_RUNNING   = "RUNNING"
STATUS_COMPLETED = "COMPLETED"
STATUS_FAILED    = "FAILED"
STATUS_HITL_WAIT = "WAITING_FOR_HUMAN"
STATUS_SKIPPED   = "SKIPPED"

# ── HITL Types ─────────────────────────────────────────────────────────────────
HITL_VALIDATE_SUMMARY = "VALIDATE_SUMMARY"    # Stage 1
HITL_EMAIL_APPROVAL   = "EMAIL_APPROVAL"       # Stage 2, 4
HITL_MEETING_REVIEW   = "MEETING_REVIEW"       # Stage 3 (optional)
HITL_CRITICAL_REVIEW  = "CRITICAL_REVIEW"      # Stage 5
HITL_ELIGIBILITY      = "ELIGIBILITY_APPROVAL" # Stage 9
HITL_SCORE_VALIDATION = "SCORE_VALIDATION"     # Stage 10
HITL_REFLECTION_REVIEW = "REFLECTION_REVIEW"   # Stage 12
HITL_FINAL_APPROVAL   = "FINAL_APPROVAL"       # Stage 13
HITL_FINAL_REPORT     = "FINAL_REPORT_APPROVAL" # Stage 13

HITL_TIMEOUT_SECONDS  = 10800                  # 3 hours

# ── Evaluation ─────────────────────────────────────────────────────────────────
QCBS_QUALITY_WEIGHT   = 0.70
QCBS_FINANCIAL_WEIGHT = 0.30
EVAL_METHOD_QCBS      = "QCBS"
EVAL_METHOD_L1        = "L1"

# ── RAG / ChromaDB ──────────────────────────────────────────────────
CHROMA_PERSIST_DIR        = "chroma_db"          # local folder for vector store
CHROMA_COLLECTION_PREFIX  = "tender_"            # prefix for collection names
CHROMA_COMPANY_COLLECTION = "company_profile"    # singleton — company data collection
RAG_TOP_K                 = 5                    # default chunks returned per search
RAG_CHUNK_SIZE            = 15000                # chars per chunk sent to ChromaDB
RAG_CHUNK_OVERLAP         = 2000                 # overlap between consecutive chunks