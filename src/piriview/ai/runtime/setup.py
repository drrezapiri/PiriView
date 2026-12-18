"""Session-only qualification evidence; never a persistent model trust grant."""
from copy import deepcopy

IDENTITY = ('python', 'platform', 'versions', 'inventory_sha256')


def qualification_record(result):
    return deepcopy({**{key: result[key] for key in IDENTITY},
                     'smoke': result['smoke'],
                     'qualified_job_id': result.get('setup_origin') or result['job_id']})


def validate_setup(result, request):
    if type(result.get('setup_reused')) is not bool:
        raise ValueError('Missing batch qualification reuse evidence')
    if result['setup_reused']:
        prior = request.get('setup')
        if (not prior or any(result[key] != prior[key] for key in IDENTITY)
                or result['smoke'] != prior['smoke']
                or result.get('setup_origin') != prior['qualified_job_id']):
            raise ValueError('Batch setup reuse differs from the validated qualification')
    elif result.get('setup_origin') is not None:
        raise ValueError('Fresh qualification cannot claim a previous job')
