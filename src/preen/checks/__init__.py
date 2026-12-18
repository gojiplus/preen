"""Check framework for preen.

This module provides the base infrastructure for running checks and the
registry of all built-in checks.
"""

from .audit import AuditCheck
from .base import Check, CheckResult, Fix, Impact, Issue, Severity
from .changelog import ChangelogCheck
from .ci_matrix import CIMatrixCheck
from .citation import CitationCheck
from .codespell import CodespellCheck
from .depgroups import DepgroupsCheck
from .deps import DepsCheck
from .deptree import DeptreeCheck
from .discoverability import DiscoverabilityCheck
from .dropped_args import DroppedArgsCheck
from .duplicates import DuplicateCodeCheck
from .examples import ExamplesCheck
from .files import RequiredFilesCheck
from .license import LicenseCheck
from .links import LinkCheck
from .metadata import MetadataCheck
from .precommit import PreCommitCheck
from .pydoclint import PydoclintCheck
from .pyright import PyrightCheck
from .pytest_config import PytestConfigCheck
from .python_floor import PythonFloorCheck
from .removed_tests import RemovedTestsCheck
from .ruff import RuffCheck
from .runner import run_checks
from .runtime_assets import RuntimeAssetsCheck
from .skip_on_error import SkipOnErrorCheck
from .structure import StructureCheck
from .template import TemplateCheck
from .tests import TestsCheck
from .version import VersionCheck
from .workflows import WorkflowsCheck

ALL_CHECKS: list[type[Check]] = [
    TemplateCheck,
    RuffCheck,
    TestsCheck,
    RemovedTestsCheck,
    SkipOnErrorCheck,
    CitationCheck,
    ChangelogCheck,
    DepsCheck,
    DeptreeCheck,
    DepgroupsCheck,
    DroppedArgsCheck,
    DuplicateCodeCheck,
    AuditCheck,
    CIMatrixCheck,
    StructureCheck,
    RuntimeAssetsCheck,
    RequiredFilesCheck,
    ExamplesCheck,
    PreCommitCheck,
    WorkflowsCheck,
    VersionCheck,
    LicenseCheck,
    LinkCheck,
    MetadataCheck,
    DiscoverabilityCheck,
    PydoclintCheck,
    PyrightCheck,
    PytestConfigCheck,
    CodespellCheck,
    PythonFloorCheck,
]

__all__ = [
    "ALL_CHECKS",
    "Check",
    "CheckResult",
    "Fix",
    "Impact",
    "Issue",
    "RuntimeAssetsCheck",
    "Severity",
    "WorkflowsCheck",
    "run_checks",
]
