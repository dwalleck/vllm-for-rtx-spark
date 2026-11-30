"""
Copyright (c) 2025 by FlashInfer team.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

# Modified from FlashInfer 0.7.0.post1 (commit 946200de1ae94fc93fdd0926f0a13afd1fa7f0f1), Apache-2.0,
# for vllm-for-rtx-spark: on Windows, gen_sampling_module returns the prebuilt native sampling spec.
# See LICENSE and NOTICE in the flashinfer package directory.

from . import env as jit_env
from .core import JitSpec, gen_jit_spec


def gen_sampling_module() -> JitSpec:
    import sys
    if sys.platform == 'win32':
        from vllm._rtx_spark.recipes.qwen3_8.helpers.native_sampling import gen_native_sampling_spec
        return gen_native_sampling_spec()
    return gen_jit_spec(
        "sampling",
        [
            jit_env.FLASHINFER_CSRC_DIR / "sampling.cu",
            jit_env.FLASHINFER_CSRC_DIR / "renorm.cu",
            jit_env.FLASHINFER_CSRC_DIR / "flashinfer_sampling_binding.cu",
        ],
    )
