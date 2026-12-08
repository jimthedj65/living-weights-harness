#!/bin/sh
# usage: compile.sh OUTDIR TOOL(glslc|glslang) EXTRA...
out=$1; tool=$2; shift 2; mkdir -p $out; cd /src/zig/kernels/vulkan
c(){ n=$1; f=$2; shift 2
  if [ $tool = glslc ]; then glslc --target-env=vulkan1.2 -fshader-stage=compute "$@" $EXTRA -o $out/$n.spv $f 2>>$out/err.log
  else glslangValidator --target-env vulkan1.2 -S comp "$@" $EXTRA -o $out/$n.spv $f >>$out/err.log 2>&1; fi; }
EXTRA="$*"
c dense qwen4_bf16_projection.comp
for s in sum norm mix activation writeback swiglu; do c hc_$s qwen4_hc.comp -DQ4_HC_$(echo $s | tr a-z A-Z); done
for s in gate conv; do c ple_$s qwen4_ple.comp -DQ4_PLE_$(echo $s | tr a-z A-Z); done
for s in prepare recurrence output; do c gdn_$s qwen4_gdn.comp -DQ4_GDN_$(echo $s | tr a-z A-Z); done
for s in prepare pool score select parts merge; do c qsa_$s qwen4_qsa.comp -DQ4_QSA_$(echo $s | tr a-z A-Z); done
c tfq6_prepare_bf16 tfq6_a8_prepare.comp; c tfq6_prepare_f32 tfq6_a8_prepare.comp -DACT_F32
c tfq6_project_bf16 tfq6_a8_project.comp -DOUT_BF16; c tfq6_project_f32 tfq6_a8_project.comp
c route qwen4_moe.comp -DQWEN4_ROUTE; c mix qwen4_moe.comp -DQWEN4_MIX; c expert_act qwen4_moe.comp -DQWEN4_TFQ6_SWIGLU
c finite_logits finite_logits.comp; c argreduce_chunk argreduce_chunk.comp; c argreduce_combine argreduce_combine.comp
