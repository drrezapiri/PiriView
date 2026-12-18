"""Run pytest with the complete-collection CI partition plugin."""
import sys
import pytest
import ci_shard

if __name__ == '__main__':
    raise SystemExit(pytest.main(sys.argv[1:], plugins=[ci_shard]))
