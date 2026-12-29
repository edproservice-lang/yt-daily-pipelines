#!/usr/bin/env python3
"""Local free image gen (RealVisXL V4.0 Lightning, CPU bf16, 896x512, 4 steps). Usage: sd_images.py jobs.json
jobs.json: [{"prompt":..., "prompt_2":..., "seed":int, "out":path}]; skips existing outputs.
Memory-lean: encodes all prompts first, then frees the text encoders; fp32 tiled VAE decode (bf16 VAE gives line artifacts)."""
import gc, json, os, sys, time, torch
from pathlib import Path
from diffusers import StableDiffusionXLPipeline, DPMSolverMultistepScheduler, AutoencoderKL

t_all = time.time()
torch.set_num_threads(os.cpu_count() or 4)
M = "/workspace/youtube-novelinha/sdenv/models/realvisxl4l"
NEG = "text, watermark, logo, signature, letters, words, caption, cartoon, anime, illustration, painting, 3d render, deformed, distorted face, extra fingers, bad hands, blurry, lowres, child, kid, nsfw, nude"

try:
    cpuinfo = Path("/proc/cpuinfo").read_text(errors="ignore")
    model_line = next((l.split(":", 1)[1].strip() for l in cpuinfo.splitlines() if l.startswith("model name")), "unknown")
    has_bf16 = ("avx512_bf16" in cpuinfo) or ("amx_bf16" in cpuinfo)
    print(f"CPU: {model_line} | cores={os.cpu_count()} | hw_bf16={has_bf16}", flush=True)
except Exception:
    pass

jobs = [j for j in json.load(open(sys.argv[1])) if not Path(j["out"]).exists()]
if not jobs:
    print("nothing to do", flush=True)
    sys.exit()

pipe = StableDiffusionXLPipeline.from_pretrained(M, torch_dtype=torch.bfloat16, variant="fp16", use_safetensors=True)
pipe.scheduler = DPMSolverMultistepScheduler.from_config(pipe.scheduler.config, algorithm_type="sde-dpmsolver++", timestep_spacing="trailing")
pipe.set_progress_bar_config(disable=True)
emb = []
with torch.inference_mode():
    for j in jobs:
        pe, npe, ppe, nppe = pipe.encode_prompt(
            prompt=j["prompt"], prompt_2=j.get("prompt_2"), device="cpu", num_images_per_prompt=1,
            do_classifier_free_guidance=True, negative_prompt=NEG, negative_prompt_2=NEG,
        )
        emb.append((pe, npe, ppe, nppe))
pipe.text_encoder = None
pipe.text_encoder_2 = None
gc.collect()
# VAE loaded straight to fp32 from fp16 weights (bf16-cast VAE weights cause coloured dashed-line artifacts)
pipe.vae = AutoencoderKL.from_pretrained(M, subfolder="vae", variant="fp16", torch_dtype=torch.float32)
pipe.enable_vae_tiling()
gc.collect()
print(f"encoded {len(jobs)} prompts in {time.time()-t_all:.1f}s", flush=True)

for idx, (j, (pe, npe, ppe, nppe)) in enumerate(zip(jobs, emb), 1):
    t = time.time()
    g = torch.Generator("cpu").manual_seed(j["seed"])
    w = int(j.get("w", 896))
    h = int(j.get("h", 512))
    steps = int(j.get("steps", 4))
    with torch.inference_mode():
        lat = pipe(
            prompt_embeds=pe, negative_prompt_embeds=npe,
            pooled_prompt_embeds=ppe, negative_pooled_prompt_embeds=nppe,
            num_inference_steps=steps, guidance_scale=j.get("cfg", 1.8),
            width=w, height=h, generator=g, output_type="latent",
        ).images
        img = pipe.vae.decode(lat.to(torch.float32) / pipe.vae.config.scaling_factor).sample
        im = pipe.image_processor.postprocess(img, output_type="pil")[0]
    del lat, img
    gc.collect()
    Path(j["out"]).parent.mkdir(parents=True, exist_ok=True)
    im.save(j["out"])
    print(f"img {idx}/{len(jobs)} {Path(j['out']).name} {w}x{h} s={steps} {time.time()-t:.1f}s (total {time.time()-t_all:.0f}s)", flush=True)
print(f"all {len(jobs)} images done in {time.time()-t_all:.1f}s", flush=True)
