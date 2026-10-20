"""Use disposable root policy only for explicitly prepared local source tests.

Installed acceptance has no local worker override and uses the product factory.
Product code never reads these test environment variables.
"""
import os
from pathlib import Path
from unittest.mock import patch


def programming_group_for_test():
    if not (os.environ.get('INVARIANT_TEST_PROJECT_WORKER_ROOT')
            or os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')):
        from aggregate_scope import prepare_programming_group
        return prepare_programming_group()
    from aggregate_scope import _Policy, _prepare
    from test_aggregate_scope import read_fixture
    record = read_fixture(Path(os.environ['INVARIANT_AGGREGATE_TEST_ROOT']))
    policy = _Policy(record['unit'], Path(record['fragment']),
        tuple((Path(path), data.encode()) for path, data in record['files']), tasks=32)
    return _prepare(policy)


def use_local_worker_policy(test_class):
    if not (os.environ.get('INVARIANT_TEST_PROJECT_WORKER_ROOT')
            or os.environ.get('INVARIANT_TEST_SYSTEM_GUARD_ROOT')):
        return
    replacement = patch('project_worker_host.prepare_programming_group', side_effect=programming_group_for_test)
    replacement.start()
    test_class.addClassCleanup(replacement.stop)
