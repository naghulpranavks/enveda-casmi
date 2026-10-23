"""
Push Championship SOTA v7 to Kaggle using Quick Save (NO cloud execution).
Pushes to notebook: naghulpranavks/casmi26-championship-sota-v7
Execution Type: KernelExecutionType.QUICK_SAVE (Saved draft only, does NOT execute or submit).
"""

import json
import os
from kaggle.api.kaggle_api_extended import KaggleApi
from kagglesdk.kernels.types.kernels_api_service import ApiSaveKernelRequest, KernelExecutionType

def push_v7_quicksave():
    folder = "dist/championship_sota_v7"
    meta_file = os.path.join(folder, "kernel-metadata.json")
    with open(meta_file, 'r', encoding='utf-8') as f:
        meta_data = json.load(f)
        
    title = meta_data.get("title")
    code_path = meta_data.get("code_file")
    code_file = os.path.join(folder, code_path)
    
    slug = meta_data.get("id")
    language = meta_data.get("language", "python")
    kernel_type = meta_data.get("kernel_type", "notebook")
    
    dataset_sources = meta_data.get("dataset_sources", [])
    competition_sources = meta_data.get("competition_sources", [])
    kernel_sources = meta_data.get("kernel_sources", [])
    model_sources = meta_data.get("model_sources", [])
    
    with open(code_file, 'r', encoding='utf-8') as f:
        script_body = f.read()
        
    if kernel_type == "notebook":
        json_body = json.loads(script_body)
        if "cells" in json_body:
            for cell in json_body["cells"]:
                if "outputs" in cell and cell["cell_type"] == "code":
                    cell["outputs"] = []
                if "source" in cell and isinstance(cell["source"], list):
                    cell["source"] = "".join(cell["source"])
        script_body = json.dumps(json_body)
        
    print(f"Authenticating Kaggle API...")
    api = KaggleApi()
    api.authenticate()
    
    print(f"Preparing Quick Save push for {slug} ({title})...")
    with api.build_kaggle_client() as kaggle:
        request = ApiSaveKernelRequest()
        request.slug = slug
        request.new_title = title
        request.text = script_body
        request.language = language
        request.kernel_type = kernel_type
        request.is_private = meta_data.get("is_private", True)
        request.enable_gpu = meta_data.get("enable_gpu", True)
        request.enable_tpu = meta_data.get("enable_tpu", False)
        request.enable_internet = meta_data.get("enable_internet", False)
        request.dataset_data_sources = dataset_sources
        request.competition_data_sources = competition_sources
        request.kernel_data_sources = kernel_sources
        request.model_data_sources = model_sources
        request.category_ids = meta_data.get("keywords", [])
        request.docker_image = meta_data.get("docker_image", None)
        request.machine_shape = meta_data.get("machine_shape", "NvidiaTeslaT4")
        
        # KEY SETTING: QUICK_SAVE (do NOT run / execute on cloud)
        request.kernel_execution_type = KernelExecutionType.QUICK_SAVE
        
        print("Sending save_kernel request with KernelExecutionType.QUICK_SAVE...")
        response = kaggle.kernels.kernels_api_client.save_kernel(request)
        print("=" * 60)
        print("KAGGLE QUICK SAVE SUCCESSFUL:")
        print(f"  URL: https://www.kaggle.com/code/{slug}")
        print(f"  Kernel URL: {response.url}")
        print(f"  Version Number: {response.version_number}")
        print(f"  Execution Type: QUICK_SAVE (Saved only, Not running)")
        print(f"  Error: {response.error}")
        print("=" * 60)
        return response

if __name__ == '__main__':
    push_v7_quicksave()
