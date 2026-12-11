#!/usr/bin/env python3
"""Reusable Kaggle Stable Diffusion GPU runner.

- Reads jobs.json with [{prompt, prompt_2, seed, out}, ...]
- Deploys a Kaggle kernel with enable_gpu: true, enable_internet: true
- Polls until generation completes
- Downloads generated images via kaggle kernels output
- Falls back cleanly to local CPU if KAGGLE_API_TOKEN is missing

Usage (from repo root):
    python kaggle_sd_runner.py jobs.json [work_dir]

work_dir defaults to $WORK/images/ relative to repo root.
"""

import os
import sys
import json
import time
import subprocess
import tempfile
import shutil
from pathlib import Path


def run_kaggle_gpu_render(jobs_json_path: Path, work_dir: Path, kernel_name: str = "edproservice-lang/yt-sd-gpu"):
    """Run Stable Diffusion image generation on Kaggle's 2x T4 GPU.

    Args:
        jobs_json_path: Path to jobs.json with [{prompt, prompt_2, seed, out}, ...]
        work_dir: Working directory where generated images should end up in images/
        kernel_name: Kaggle kernel identifier to create/poll/download from
    """
    kaggle_token = os.environ.get("KAGGLE_API_TOKEN")
    kaggle_username = os.environ.get("KAGGLE_USERNAME")

    if not kaggle_token or not kaggle_username:
        print(
            "KAGGLE_API_TOKEN not set, falling back to local CPU execution..."
        )
        fallback_sd = Path("/workspace/gem-1210/yt/desfecho/pipeline/sd_images.py")
        if fallback_sd.exists():
            subprocess.run(
                [sys.executable, str(fallback_sd), str(jobs_json_path)],
                check=True,
            )
        else:
            print("Local sd_images.py not found; cannot fall back.")
        return

    # Create temporary kernel directory with everything needed
    tmp_dir = Path(tempfile.mkdtemp(prefix="kaggle_sd_runner_"))

    try:
        # --- Copy sd_images.py adapted for Kaggle GPU (reads jobs.json, saves to /kaggle_simulations/output/) ---
        # We'll create a lightweight runner script that:
        #   1. Loads RealVisXL V4.0 Lightning from HF Hub (internet enabled)
        #   2. Reads jobs.json
        #   3. Generates images and saves to /kaggle_simulations/output/
        #   4. Exits cleanly

        runner_script = tmp_dir / "sd_kernel_runner.py"
        runner_script.write_text(
            _kernel_runner_script(jobs_json_path.name)
        )

        # Copy jobs.json
        shutil.copy2(jobs_json_path, tmp_dir / "jobs.json")

        # Copy kernel-metadata.json template and update kernel id
        kmeta_src = Path("/workspace/kaggle-setup/desfecho-gpu/kernel-metadata.json")
        shutil.copy2(kmeta_src, tmp_dir / "kernel-metadata.json")

        # Update kernel-metadata.json with the correct kernel name
        kmeta = json.loads((tmp_dir / "kernel-metadata.json").read_text())
        kmeta["id"] = kernel_name
        kmeta["title"] = "YouTube Daily GPU Image Render"
        # ensure enable_gpu and enable_internet are true
        kmeta["enable_gpu"] = "true"
        kmeta["enable_internet"] = "true"
        # clear model sources since we load from HF Hub at runtime
        kmeta["model_sources"] = []
        (tmp_dir / "kernel-metadata.json").write_text(json.dumps(kmeta, indent=2))

        # Copy requirements if needed (diffusers, torch, etc.) - the kernel will install them
        # but we ensure the script is self-contained.

        print(f"Creating Kaggle kernel: {kernel_name} ...")
        create_result = subprocess.run(
            ["kaggle", "kernels", "create", "-p", kernel_name, "--dir", str(tmp_dir)],
            capture_output=True,
            text=True,
        )

        if create_result.returncode != 0:
            print(
                f"Kernel creation failed (return {create_result.returncode}): "
                f"{create_result.stderr}"
            )
            print("Falling back to local CPU execution...")
            fallback_sd = Path("/workspace/gem-1210/yt/desfecho/pipeline/sd_images.py")
            if fallback_sd.exists():
                subprocess.run(
                    [sys.executable, str(fallback_sd), str(jobs_json_path)],
                    check=True,
                )
            else:
                print("Local sd_images.py not found; cannot fall back.")
            return

        print("Kernel created. Polling status ...")

        # Poll until complete or timeout (8 minutes)
        max_wait = 480  # 8 minutes * 60s
        waited = 0
        final_status = ""

        while waited < max_wait:
            status_result = subprocess.run(
                ["kaggle", "kernels", "status", "-p", kernel_name],
                capture_output=True,
                text=True,
            )
            final_status = status_result.stdout.strip()
            print(f"Kernel status: {final_status}")

            # Check for completion
            status_lower = final_status.lower()
            if "completed" in status_lower:
                print("Kernel run completed!")
                break
            if "failed" in status_lower or "error" in status_lower:
                print("Kernel failed, falling back to local CPU...")
                fallback_sd = Path("/workspace/gem-1210/yt/desfecho/pipeline/sd_images.py")
                if fallback_sd.exists():
                    subprocess.run(
                        [sys.executable, str(fallback_sd), str(jobs_json_path)],
                        check=True,
                    )
                else:
                    print("Local sd_images.py not found; cannot fall back.")
                return
            time.sleep(20)
            waited += 20

        if waited >= max_wait:
            print("Timeout waiting for kernel completion, falling back to local...")
            fallback_sd = Path("/workspace/gem-1210/yt/desfecho/pipeline/sd_images.py")
            if fallback_sd.exists():
                subprocess.run(
                    [sys.executable, str(fallback_sd), str(jobs_json_path)],
                    check=True,
                )
            else:
                print("Local sd_images.py not found; cannot fall back.")
            return

        # Download generated images via kaggle kernels output
        print("Downloading kernel outputs ...")
        output_result = subprocess.run(
            ["kaggle", "kernels", "output", "-p", kernel_name, "-d", str(work_dir / "images")],
            capture_output=True,
            text=True,
        )

        print(output_result.stdout)
        if output_result.stderr and output_result.returncode != 0:
            print(f"Output download issues: {output_result.stderr}")

        # Verify some images were downloaded
        images_dir = work_dir / "images"
        if images_dir.exists():
            downloaded = list(images_dir.rglob("*.png")) + list(images_dir.rglob("*.jpg"))
            print(f"Downloaded {len(downloaded)} image(s) to {images_dir}")

    finally:
        # Cleanup temporary kernel directory
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _kernel_runner_script(jobs_filename: str) -> str:
    """Return the Python source code that runs inside the Kaggle kernel.

    This script:
    - Loads RealVisXL V4.0 Lightning from HF Hub
    - Reads jobs.json from the kernel working directory
    - Generates all images, saving each to /kaggle_simulations/output/<basename>
    - Exits with code 0 on success
    """
    return f'''#!/usr/bin/env python3
import json, os, sys, time, gc, torch
from pathlib import Path
from diffusers import StableDiffusionXLPipeline, DPMSolverMultistepScheduler, AutoencoderKL

print("Loading RealVisXL_V4.0_Lightning model on Kaggle GPU...")
print(f"PyTorch version: {{torch.__version__}}")

# Load the model from Hugging Face Hub
model_id = "SG161222/RealVisXL_V4.0_Lightning"
pipe = StableDiffusionXLPipeline.from_pretrained(
    model_id,
    torch_dtype=torch.float16,
    use_safetensors=True,
    variant="fp16",
)
pipe.scheduler = DPMSolverMultistepScheduler.from_config(
    pipe.scheduler.config, algorithm_type="sde-dpmsolver++", timestep_spacing="trailing"
)
pipe.set_progress_bar_config(disable=True)
pipe = pipe.to("cuda")

# Enable memory optimization for free GPU
pipe.enable_model_cpu_offload()

# Read jobs.json
jobs = json.load(open("{jobs_filename}"))
jobs = [j for j in jobs if not Path(j["out"]).exists()]
if not jobs:
    print("nothing to do")
    sys.exit(0)

NEG = "text, watermark, logo, signature, letters, words, caption, cartoon, anime, illustration, painting, 3d render, deformed, distorted face, extra fingers, bad hands, blurry, lowres, child, kid, nsfw, nude"

print(f"Rendering {{len(jobs)}} images ...")

# Encode all prompts first, then free text encoders (memory-lean approach)
emb = []
with torch.inference_mode():
    for j in jobs:
        pe, npe, ppe, nppe = pipe.encode_prompt(
            prompt=j["prompt"],
            prompt_2=j.get("prompt_2"),
            device="cuda",
            num_images_per_prompt=1,
            do_classifier_free_guidance=True,
            negative_prompt=NEG,
            negative_prompt_2=NEG,
        )
        emb.append((pe, npe, ppe, nppe))

# Free text encoders to save VRAM
pipe.text_encoder = None
pipe.text_encoder_2 = None
gc.collect()

# Load VAE in fp32 to avoid bf16 line artifacts
pipe.vae = AutoencoderKL.from_pretrained(
    model_id,
    subfolder="vae",
    variant="fp16",
    torch_dtype=torch.float32,
)
gc.collect()

# Render each image and save to /kaggle_simulations/output/
output_dir = Path("/kaggle_simulations/output")
output_dir.mkdir(parents=True, exist_ok=True)

for i, j in zip(range(len(jobs)), emb):
    pe, npe, ppe, nppe = emb[i]
    j = jobs[i]
    g = torch.Generator("cpu").manual_seed(j["seed"])
    with torch.inference_mode():
        lat = pipe(
            prompt_embeds=pe,
            negative_prompt_embeds=npe,
            pooled_prompt_embeds=ppe,
            negative_pooled_prompt_embeds=nppe,
            num_inference_steps=j.get("steps", 5),
            guidance_scale=j.get("cfg", 1.8),
            width=j.get("w", 1024),
            height=j.get("h", 576),
            generator=g,
            output_type="latent",
        ).images
    img = pipe.vae.decode(lat.to(torch.float32) / pipe.vae.config.scaling_factor).sample
    im = pipe.image_processor.postprocess(img, output_type="pil")[0]
    out_path = output_dir / Path(j["out"]).name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path)
    print("img " + Path(j["out"]).name + " " + str(time.time() - t) + "s", flush=True)

print(f"All {{len(jobs)}} images rendered to /kaggle_simulations/output/")
'''


if __name__ == "__main__":
    args = sys.argv[1:]
    jobs_path = Path(args[0]) if args else Path("jobs.json")
    work_dir_str = args[1] if len(args) > 1 else None
    work_dir = Path(work_dir_str).resolve() if work_dir_str else Path("images").resolve()

    if not jobs_path.exists():
        print(f"ERROR: {jobs_path} not found. Create jobs.json first.")
        sys.exit(1)

    run_kaggle_gpu_render(jobs_path, work_dir)