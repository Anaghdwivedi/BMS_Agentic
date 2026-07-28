"""
ReportAgent — Phase 13: Evaluation & Ranking Report
=====================================================
Location: app/agents/report_agent.py

Final synthesis agent that aggregates all previous stage data,
renders professional HTML/PDF reports using Jinja2 templates,
and provides ranking and justification for award decisions.
"""
import os
import json
from datetime import datetime
from jinja2 import Environment, FileSystemLoader
from app.core.logger import get_logger
from app.core.constants import (
    QCBS_QUALITY_WEIGHT, QCBS_FINANCIAL_WEIGHT
)

AGENT_REPORT_GEN = "ReportAgent"

logger = get_logger(__name__)


class ReportAgent:
    """
    Phase 13 Agent — Final Output & Reporting.
    
    Generates professional evaluation reports and vendor ranking summaries.
    """
    name = AGENT_REPORT_GEN

    def __init__(self, template_dir: str = "app/templates"):
        self.template_dir = template_dir
        self.env = Environment(loader=FileSystemLoader(self.template_dir))
        # Add a custom filter for number formatting
        self.env.filters['number_format'] = lambda value: "{:,.2f}".format(value) if value else "0.00"
        
        logger.info(f"[{self.name}] Initialized with templates from {template_dir}")

    def generate_report(self, tender_id: str, context: dict) -> dict:
        """
        Synthesize all stage data and generate a final evaluation report.
        
        Args:
            tender_id: The tender ID
            context: Aggregated data from all previous stages (8-12)
            
        Returns:
            dict: {
                "status": "COMPLETED" | "FAILED",
                "report_html": str,
                "summary_json": dict,
                "message": str
            }
        """
        logger.info(f"[{self.name}] Generating final report for {tender_id}")

        try:
            # 1. Prepare template context
            report_data = self._prepare_context(tender_id, context)
            
            # 2. Render HTML
            template = self.env.get_template("report_template.html")
            report_html = template.render(**report_data)
            
            # 3. Create summary JSON
            summary_json = {
                "tender_id": tender_id,
                "generated_at": report_data["generated_at"],
                "final_qcbs_score": report_data["final_qcbs_score"],
                "award_decision": report_data["award_decision"],
                "grade": report_data["grade"],
                "eligibility_status": report_data["eligibility_status"],
                "is_clean": report_data["is_clean"],
                "failed_rules_count": len(report_data.get("failed_rules", [])),
                "total_bid_cr": report_data["total_bid_cr"]
            }

            return {
                "status": "COMPLETED",
                "report_html": report_html,
                "summary_json": summary_json,
                "message": f"Report generated successfully for {tender_id}"
            }

        except Exception as e:
            logger.error(f"[{self.name}] Report generation failed: {e}")
            return {
                "status": "FAILED",
                "message": f"Report generation error: {str(e)}"
            }

    def _prepare_context(self, tender_id: str, context: dict) -> dict:
        """Helper to map flat context data to structured template data."""
        
        # Extract from Stage 12 reflection
        reflection = context.get("stage_12_validation_report", {})
        scores = reflection.get("validated_scores", {})
        
        # Extract from Stage 11 decision
        decision = context.get("stage_11_report", {})
        
        # Extract from Stage 10 financial
        financial = context.get("stage_10_scorecard", {})
        price_matrix = financial.get("price_matrix", {}).get("categories", [])
        
        # Extract from Stage 9 technical
        technical = context.get("stage_9_scorecard", {})
        tech_dims = technical.get("dimension_scores", [])

        # Build context
        return {
            "tender_id": tender_id,
            "tender_title": context.get("tender_summary", {}).get("title", "N/A"),
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            
            # Key Metrics
            "final_qcbs_score": scores.get("final_qcbs_score", 0),
            "grade": scores.get("grade", "N/A"),
            "eligibility_status": scores.get("eligibility_status", "N/A"),
            "award_decision": scores.get("award_decision", "N/A"),
            "evaluation_method": context.get("evaluation_method", "QCBS"),
            
            # Weights
            "technical_weight": int(QCBS_QUALITY_WEIGHT * 100),
            "financial_weight": int(QCBS_FINANCIAL_WEIGHT * 100),
            "quality_weight_factor": QCBS_QUALITY_WEIGHT,
            "financial_weight_factor": QCBS_FINANCIAL_WEIGHT,
            
            # Narrative & Details
            "award_narrative": decision.get("award_narrative", "No justification provided."),
            "conditions": decision.get("conditions", []),
            "next_steps": decision.get("next_steps", []),
            
            # Scoring
            "technical_dimensions": tech_dims,
            "quality_score": scores.get("quality_score", 0),
            "quality_contribution": scores.get("quality_contribution", 0),
            
            # Financials
            "total_bid_cr": scores.get("total_bid_cr", 0),
            "budget_ceiling_cr": scores.get("budget_ceiling_cr", 0),
            "budget_utilization_pct": context.get("stage_10_scorecard", {}).get("budget_utilization_pct", 0),
            "financial_score": scores.get("financial_score", 0),
            "financial_contribution": scores.get("financial_contribution", 0),
            "price_matrix": price_matrix,
            
            # Guardrails
            "is_clean": reflection.get("is_clean", False),
            "failed_rules": reflection.get("critical_failures", []) + reflection.get("warning_flags", []),
            
            # Metadata
            "agent_name": self.name,
            "hitl_reviewer": reflection.get("hitl_reviewer", "N/A"),
            "audit_trail": context.get("audit_trail", [])
        }

    def convert_to_pdf(self, html_path: str, pdf_path: str) -> bool:
        """
        Optional conversion from HTML to PDF using PyMuPDF (fitz).
        Uses the Story API for rich HTML layout and multi-page support.
        """
        try:
            import fitz
            doc = fitz.open()

            # Read HTML file
            with open(html_path, 'r', encoding='utf-8') as f:
                html_content = f.read()

            # Create a Story from the HTML content
            story = fitz.Story(html_content)
            
            # 72 points = 1 inch, so 36pt = 0.5 inch margins
            margin = 36
            
            while True:
                # Add a new page
                page = doc.new_page()
                # Determine where on the page the HTML can be placed
                # rect is the available space (page rect minus margins)
                rect = page.rect + (margin, margin, -margin, -margin)
                
                # Try to place the remains of the story in the rect
                where = story.place(rect)
                
                # Draw the placed content onto the page
                story.draw(page, where)
                
                # If everything has been placed, we are done
                if where.last:
                    break
            
            doc.save(pdf_path)
            doc.close()
            logger.info(f"[{self.name}] PDF generated: {pdf_path}")
            return True
                
        except Exception as e:
            logger.error(f"[{self.name}] PDF conversion failed: {e}")
            return False
