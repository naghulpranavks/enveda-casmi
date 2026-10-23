import requests
import os
from kaggle import api
from kagglesdk.kernels.types.kernels_api_service import ApiListKernelSessionOutputRequest

api.authenticate()

def download_file_from_kernel(owner_slug, kernel_slug, target_file, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    with api.build_kaggle_client() as client:
        req = ApiListKernelSessionOutputRequest()
        req.user_name = owner_slug
        req.kernel_slug = kernel_slug
        page = 0
        while True:
            page += 1
            resp = client.kernels.kernels_api_client.list_kernel_session_output(req)
            print(f'[{kernel_slug}] Page {page}: {len(resp.files)} files, next_token={bool(resp.next_page_token)}')
            for f in resp.files:
                if f.file_name == target_file:
                    print(f'[{kernel_slug}] FOUND {f.file_name}! Downloading to {out_dir}...')
                    dl_resp = requests.get(f.url, stream=True)
                    target_path = os.path.join(out_dir, os.path.basename(f.file_name))
                    with open(target_path, 'wb') as out:
                        out.write(dl_resp.content)
                    print(f'[{kernel_slug}] Downloaded {target_path} ({os.path.getsize(target_path)} bytes)')
                    return target_path
            if not resp.next_page_token:
                break
            req.page_token = resp.next_page_token
    print(f'[{kernel_slug}] {target_file} not found!')
    return None

p = download_file_from_kernel('naghulpranavks', 'casmi26-closing-the-evidence-gap-462', 'submission.csv', 'scratch/out_evidence_gap')
