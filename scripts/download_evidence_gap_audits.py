import requests
import os
from kaggle import api
from kagglesdk.kernels.types.kernels_api_service import ApiListKernelSessionOutputRequest

api.authenticate()

def download_audit_files(owner_slug, kernel_slug, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    targets = ['release_audit.json', 'challenger_comparison.csv', 'challenger_control_metric.csv', 'candidate_audit.json', 'experiment_verification.json']
    found = set()
    with api.build_kaggle_client() as client:
        req = ApiListKernelSessionOutputRequest()
        req.user_name = owner_slug
        req.kernel_slug = kernel_slug
        while True:
            resp = client.kernels.kernels_api_client.list_kernel_session_output(req)
            for f in resp.files:
                base_name = os.path.basename(f.file_name)
                if base_name in targets:
                    print(f'Downloading {base_name}...')
                    dl_resp = requests.get(f.url, stream=True)
                    target_path = os.path.join(out_dir, base_name)
                    with open(target_path, 'wb') as out:
                        out.write(dl_resp.content)
                    found.add(base_name)
            if not resp.next_page_token or len(found) == len(targets):
                break
            req.page_token = resp.next_page_token
    print(f'Downloaded {len(found)}/{len(targets)} audit files.')

download_audit_files('naghulpranavks', 'casmi26-closing-the-evidence-gap-462', 'scratch/out_evidence_gap')
