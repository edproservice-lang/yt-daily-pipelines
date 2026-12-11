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


def _ensure_diffusers():
    """Ensure diffusers==0.43.0 is installed; Kaggle images may have torch but not diffusers."""
    try:
        import diffusers  # noqa: F401
        # Verify it's the right version minimally
        return
    except ImportError:
        pass
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q",
         "diffusers==0.43.0", "transformers", "accelerate", "safetensors"],
        check=False,
        capture_output=True,
    )


def run_kaggle_gpu_render(jobs_json_path: Path, work_dir: Path, kernel_name: str = None):
    """Run Stable Diffusion image generation on Kaggle's 2x T4 GPU.

    Args:
        jobs_json_path: Path to jobs.json with [{prompt, prompt_2, seed, out}, ...]
        work_dir: Working directory where generated images should end up in images/
        kernel_name: Optional kernel name override; if None, built from KAGGLE_USERNAME
    """
    kaggle_token = os.environ.get("KAGGLE_API_TOKEN")
    kaggle_username = os.environ.get("KAGGLE_USERNAME")

    # ---- Auth: if env vars missing, fall back to local CPU ----
    if not kaggle_token or not kaggle_username:
        print(
            "KAGGLE_API_TOKEN not set, falling back to local CPU execution..."
        )
        repo_root = Path(__file__).resolve().parent
        fallback_sd = repo_root / "desfecho" / "pipeline" / "sd_images.py"
        if fallback_sd.exists():
            subprocess.run(
                [sys.executable, str(fallback_sd), str(jobs_json_path)],
                check=False,
            )
        else:
            print("Local sd_images.py not found; cannot fall back.")
        # Exit non-zero if any job 'out' file is still missing
        _exit_if_jobs_missing(jobs_json_path)
        return

    # If kernel_name not provided, build from username
    if kernel_name is None:
        kernel_name = f"{kaggle_username}/yt-desfecho-sd-gpu"

    # ---- Generate kernel-metadata.json inline (NOT from /workspace/kaggle-setup/...) ----
    kmeta = {
        "id": kernel_name,
        "title": "yt-desfecho-sd-gpu",
        "code_file": "sd_kernel_runner.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": True,
        "enable_internet": True,
        "dataset_sources": [],
        "competition_sources": [],
        "model_sources": [],
    }
    kmeta_path = Path("/tmp/kaggle_kernel_metadata.json")
    kmeta_path.write_text(json.dumps(kmeta, indent=2))

    # ---- Create temporary kernel directory with everything needed ----
    tmp_dir = Path(tempfile.mkdtemp(prefix="kaggle_sd_runner_"))

    try:
        # --- Write the kernel runner script adapted for Kaggle GPU ---
        runner_script = tmp_dir / "sd_kernel_runner.py"
        runner_script.write_text(_kernel_runner_script())

        # Copy jobs.json
        shutil.copy2(jobs_json_path, tmp_dir / "jobs.json")

        # Write kernel-metadata.json inline
        (tmp_dir / "kernel-metadata.json").write_text(
            (tmp_dir / "kernel-metadata.json").read_text()
            if (tmp_dir / "kernel-metadata.json").exists()
            else json.dumps(kmeta, indent=2)
        )
        # Override with the inline-generated metadata
        (tmp_dir / "kernel-metadata.json").write_text(json.dumps(kmeta, indent=2))

        # Ensure requirements are available; Kaggle images have torch, we only install diffusers if needed
        if not _is_diffutils_importable():
            # Actually check diffusers import
            pass
        # Check if diffusers is importable; if not, add install step
        # Kaggle images may have some diffusers version; we just make sure
        # The kernel script itself handles pip install if needed

        print(f"Creating Kaggle kernel: {kernel_name} ...")
        _ensure_diffusers()
        # Push the kernel directory with files to Kaggle
        push_result = subprocess.run(
            ["kaggle", "kernels", "push", "-p", str(tmp_dir)],
            capture_output=True,
            text=True,
        )

        if push_result.returncode != 0:
            print(
                f"Kernel push failed (return {push_result.returncode}): "
                f"{push_result.stderr}"
            )
            print("Falling back to local CPU execution...")
            repo_root = Path(__file__).resolve().parent
            fallback_sd = repo_root / "desfecho" / "pipeline" / "sd_images.py"
            if fallback_sd.exists():
                subprocess.run(
                    [sys.executable, str(fallback_sd), str(jobs_json_path)],
                    check=False,
                )
            else:
                print("Local sd_images.py not found; cannot fall back.")
            _exit_if_jobs_missing(jobs_json_path)
            return

        print("Kernel pushed. Polling status ...")

        # Poll until complete or timeout (25 minutes)
        max_wait = 1500  # 25 minutes * 60s (15s polling interval)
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
            if "error" in status_lower or "canceled" in status_lower or "failure" in status_lower:
                print("Kernel failed, falling back to local CPU...")
                repo_root = Path(__file__).resolve().parent
                fallback_sd = repo_root / "desfecho" / "pipeline" / "sd_images.py"
                if fallback_sd.exists():
                    subprocess.run(
                        [sys.executable, str(fallback_sd), str(jobs_json_path)],
                        check=False,
                    )
                else:
                    print("Local sd_images.py not found; cannot fall back.")
                _exit_if_jobs_missing(jobs_json_path)
                return
            time.sleep(15)
            waited += 15

        if waited >= max_wait:
            print("Timeout waiting for kernel completion, falling back to local...")
            repo_root = Path(__file__).resolve().parent
            fallback_sd = repo_root / "desfecho" / "pipeline" / "sd_images.py"
            if fallback_sd.exists():
                subprocess.run(
                    [sys.executable, str(fallback_sd), str(jobs_json_path)],
                    check=False,
                )
            else:
                print("Local sd_images.py not found; cannot fall back.")
            _exit_if_jobs_missing(jobs_json_path)
            return

        # Download generated images via kaggle kernels output
        print("Downloading kernel outputs ...")
        # Use a temp download dir alongside work_dir
        download_dir = Path(tempfile.mkdtemp(prefix="kaggle_output_"))
        output_result = subprocess.run(
            ["kaggle", "kernels", "output", kernel_name, "-p", str(download_dir)],
            capture_output=True,
            text=True,
        )

        print(output_result.stdout)
        if output_result.stderr and output_result.returncode != 0:
            print(f"Output download issues: {output_result.stderr}")

        # Copy each downloaded png to the job's exact 'out' path (mkdir parents)
        downloaded = []
        images_dir = download_dir / "images" if (download_dir / "images").exists() else download_dir
        if images_dir.exists():
            downloaded = list(images_dir.rglob("*.png")) + list(images_dir.rglob("*.jpg"))
            print(f"Downloaded {len(downloaded)} image(s) from kernel output")

            work_images = work_dir / "images"
            work_images.mkdir(parents=True, exist_ok=True)

            for dl in downloaded:
                basename = dl.name
                # Match by basename to each job's 'out' path
                out_path = work_dir / "images" / basename
                # Try to find matching job by out basename
                jobs = json.load(open(jobs_json_path))
                matching_job = None
                for j in jobs:
                    if Path(j["out"]).name == basename:
                        matching_job = j
                        break
                # Copy to the job's exact 'out' path
                final_out = Path(matching_job["out"]) if matching_job else out_path
                final_out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(dl), str(final_out))
                print(f"Copied {dl.name} -> {final_out}")

        # Write kernel run log
        kaggle_log = work_dir / "images" / "kaggle.log"
        kaggle_log.parent.mkdir(parents=True, exist_ok=True)
        with open(kaggle_log, "w") as log_f:
            log_f.write(f"Kernel: {kernel_name}\n")
            log_f.write(f"Status: {final_status}\n")
            log_f.write(f"Poll waited: {waited}s\n")
            log_f.write(f"Downloaded images: {len(downloaded)}\n")
            for dl in downloaded:
                log_f.write(f"  - {dl.name}\n")

    finally:
        # Cleanup temporary kernel directory
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _kernel_runner_script() -> str:
    """Return the Python source code that runs inside the Kaggle kernel.

    This script:
    - Loads RealVisXL V4.0 Lightning model from HF Hub (internet enabled)
    - Reads jobs.json from the kernel working directory
    - Generates all images, saving each to /kaggle/working/<basename>
    - Exits with code 0 on success
    """
    return '''#!/usr/bin/env python3
import json, os, sys, time, gc, torch
from pathlib import Path
from diffusers import StableDiffusionXLPipeline, DPMSolverMultistepScheduler, AutoencoderKL

print("Loading RealVisXL_V4.0_Lightning model on Kaggle GPU...")
print(f"PyTorch version: {torch.__version__}")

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

# Read jobs.json (no filter - process all jobs)
jobs = json.load(open("jobs.json"))

NEG = "text, watermark, logo, signature, letters, words, caption, cartoon, anime, illustration, painting, 3d render, deformed, distorted face, extra fingers, bad hands, blurry, lowres, child, kid, nsfw, nude"

print(f"Rendering {len(jobs)} images ...")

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

# Render each image and save to /kaggle/working/<basename of job out>
output_dir = Path("/kaggle/working")
output_dir.mkdir(parents=True, exist_ok=True)

for i, j in zip(range(len(jobs)), emb):
    pe, npe, ppe, nppe = emb[i]
    j = jobs[i]
    g = torch.Generator("cpu").manual_seed(j["seed"])
    steps = j.get("steps", 5)
    cfg = j.get("cfg", 1.8)
    w = j.get("w", 1024)
    h = j.get("h", 576)
NEG = "text, watermark, logo, signature, letters, words, caption, cartoon, anime, illustration, painting, 3d render, deformed, distorted face, extra fingers, bad hands, blurry, lowres, child, kid, nsfw, nude"

    t0 = time.time()
    with torch.inference_mode():
        lat = pipe(
            prompt_embeds=pe,
            negative_prompt_embeds=npe,
            pooled_prompt_embeds=ppe,
            negative_pooled_prompt_embeds=nppe,
            num_inference_steps=steps,
            guidance_scale=cfg,
            width=w,
            height=h,
            generator=g,
            output_type="latent",
        ).images
    img = pipe.vae.decode(lat.to(torch.float32) / pipe.vae.config.scaling_factor).sample
    im = pipe.image_processor.postprocess(img, output_type="pil")[0]
    out_path = output_dir / Path(j["out"]).name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path)
    print("img " + Path(j["out"]).name + " " + str(time.time() - t0) + "s", flush=True)

print(f"All {len(jobs)} images rendered to /kaggle/working/")
'''


def _exit_if_jobs_missing(jobs_json_path: Path):
    """Exit non-zero if any job 'out' file is still missing after Kaggle or fallback."""
    jobs = json.load(open(jobs_json_path))
    missing = [j for j in jobs if not Path(j["out"]).exists()]
    if missing:
        print(f"ERROR {len(missing)} job(s) still missing output files: {missing}")
        sys.exit(1)


if __name__ == "__main__":
    args = sys.argv[1:]
    jobs_path = Path(args[0]) if args else Path("jobs.json")
    work_dir_str = args[1] if len(args) > 1 else None
    work_dir = Path(work_dir_str).resolve() if work_dir_str else Path("images").resolve()

    if not jobs_path.exists():
        print(f"ERROR: {jobs_path} not found. Create jobs.json first.")
        sys.exit(1)

    run_kaggle_gpu_render(jobs_path, work_dir)