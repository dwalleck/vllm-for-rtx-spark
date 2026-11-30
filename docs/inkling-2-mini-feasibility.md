# Inkling 2 Mini: preliminary RTX Spark feasibility

## Conclusion

Use the original `thinkingmachines/Inkling-2-Mini` checkpoint, not the Unsloth GGUF conversion. This is a model/runtime integration project, not a checkpoint conversion or YAML-only change. No build or GPU inference was attempted in this investigation.

## Verified facts

- The original model card describes an approximately 20 GB checkpoint with mixed NVFP4/MXFP8 precisions, recommends 32 GB or more VRAM for other platforms, and lists DGX Spark support. This is not a validation of Windows RTX Spark. [Model card](https://huggingface.co/thinkingmachines/Inkling-2-Mini/blob/main/README.md)
- Its architecture is `Inkling2LoopForConditionalGeneration`. There are 24 physical decoder layers; the middle 12 execute three times, giving 48 layer applications. It uses sparse MoE and hybrid local/global attention. [Config](https://huggingface.co/thinkingmachines/Inkling-2-Mini/blob/main/config.json), [model card](https://huggingface.co/thinkingmachines/Inkling-2-Mini/blob/main/README.md)
- The Unsloth repository is a GGUF conversion of that model. It distinguishes Unsloth Desktop files from `Mainline_Support` GGUFs for llama.cpp and other runtimes. [Unsloth card](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF/blob/main/README.md)
- This checkout pins vLLM 0.32.0 at `5df63a7203cdb9328d824a27b682e77c7b9928be`. Its pinned upstream registry contains Inkling 1 entries, not `Inkling2LoopForConditionalGeneration`. [Local development guide](development.md), [pinned registry](https://github.com/vllm-project/vllm/blob/5df63a7203cdb9328d824a27b682e77c7b9928be/vllm/model_executor/models/registry.py)
- Current upstream main registers Inkling 2, including the looped model and DSpark draft model. The official recipe advertises vLLM 0.35.0+ nightly and an Inkling-specific Docker image. That Linux deployment path does not establish Windows ARM64 support. [Current registry](https://github.com/vllm-project/vllm/blob/main/vllm/model_executor/models/registry.py), [recipe](https://recipes.vllm.ai/thinkingmachines/Inkling-2-Mini)
- Upstream has model-specific quantization metadata handling: `hf_quant_config.json` describes per-tensor precision; routed experts use NVFP4 or MXFP8, with other layers unquantized. Sharing the NVFP4 name with the Qwen recipe does not establish loader/kernel compatibility. [Quantization implementation](https://github.com/vllm-project/vllm/blob/main/vllm/models/inkling2/quant_config.py)
- The implementation has dedicated attention, short-convolution, loop and MoE code, imports older Inkling attention/convolution support, and includes SM120/SM12x kernel paths. Those paths are encouraging for RTX Spark but have not been tested here. [Implementation directory](https://github.com/vllm-project/vllm/tree/main/vllm/models/inkling2/nvidia)

## Suggested staged work (engineering judgment)

1. Pin the upstream revision used for investigation and inventory model, scheduler/KV-state, attention, quantization, native-kernel and dependency changes since this fork's pin.
2. Choose a controlled upstream rebase versus a targeted backport; the dependency inventory should decide, not just the model Python file count.
3. Build the required kernels/libraries for Windows ARM64 and sm_121, identifying Linux-only or unavailable dependencies. Verify mixed NVFP4/MXFP8 expert execution and weight layouts.
4. Bring up text-only, single-request, modest-context inference without speculative decoding or CUDA graphs. Compare tokenization, logits/generation and loop/cache behavior against a reference runtime.
5. Add an Inkling-specific recipe/config and parser settings; do not reuse Qwen MBX/CSF, PLE or MTP assumptions.
6. Enable graphs/batching, vision and DSpark incrementally, with correctness and memory checks at each stage.

Weight memory appears comfortably below the advertised 96 GB GPU allocation, but context/KV/workspaces and actual Windows commit use must be measured. No defensible implementation-time estimate is available before the dependency/build audit.

For immediate GGUF use, the author's documented llama.cpp/mainline path is more direct; Windows ARM64 availability still needs verification.
