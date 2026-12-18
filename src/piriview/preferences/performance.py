"""PERF-A display-only policies. Consumers keep scientific sampling authoritative."""
from dataclasses import dataclass

PERFORMANCE_PROFILES = ('automatic', 'fast', 'performance', 'balanced', 'quality', 'maximum')


@dataclass(frozen=True)
class DisplayPolicy:
    interactive_stride: int
    dispatch_ms: int
    settle_ms: int


def display_policy(profile, latency_ms=0.):
    """Bounded temporary density; stationary output always uses stride one.

    Automatic uses an EWMA of actual full reconstruction time. Unknown/fast
    hardware starts at full density, then adapts above 40/100 ms. Quality keeps
    native density with short coalescing; Maximum dispatches immediately.
    """
    if profile not in PERFORMANCE_PROFILES:
        raise ValueError('Unknown Performance/Quality profile')
    if profile == 'automatic':
        return DisplayPolicy(4 if latency_ms > 100 else 2 if latency_ms > 40 else 1, 8, 120)
    return {
        'fast': DisplayPolicy(4, 8, 100),
        'performance': DisplayPolicy(3, 12, 120),
        'balanced': DisplayPolicy(2, 16, 140),
        'quality': DisplayPolicy(1, 16, 100),
        'maximum': DisplayPolicy(1, 0, 0),
    }[profile]
