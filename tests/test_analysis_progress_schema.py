import inspect
import re

import app.services.analysis_orchestration_service as orchestration
from app.schemas.analysis import AnalysisProgress


def test_every_pipeline_stage_is_accepted_by_the_progress_schema():
    """
    The API rejects a progress stage the schema doesn't list, and
    then the status endpoint returns 500 while the analysis runs.
    Every stage the orchestrator records must be listed.
    """

    source = inspect.getsource(orchestration)

    stages = set(re.findall(r'\bstage = "([a-z_]+)"', source))
    stages |= set(re.findall(r'"current_stage": "([a-z_]+)"', source))

    # "initialization" is a placeholder that can only reach
    # failed_stage (free text), never current_stage.
    stages.discard("initialization")

    assert "cross_batch_conflict_detection" in stages

    for stage in stages:
        AnalysisProgress(current_stage=stage)
