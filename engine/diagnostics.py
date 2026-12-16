"""Small JSON-safe failure record. Keep the original traceback in the runner log."""
from pathlib import Path
from traceback import extract_tb
import re


def failure(exc, stage, data, log):
    trace = extract_tb(exc.__traceback__)
    frame = trace[-1] if trace else None
    location = f"{Path(frame.filename).name}:{frame.lineno} · {frame.name}" if frame else "未知位置"
    reason = str(exc).strip() or ("内部一致性检查未通过，请查看日志中的断言和调用栈。"
                                  if isinstance(exc, AssertionError) else "未提供详细原因，请查看完整运行日志。")
    steps = re.findall(r'\bStep (\d+)\s*$', log, re.M)
    context = f"{stage} · 每步 {data['DELTA_FUEL']} kg"
    if steps:
        context += f" · 最后日志 Step {steps[-1]}（从 0 计）"
    return dict(status="failed",stage=stage,step=int(steps[-1]) if steps else None,
                exception=type(exc).__name__,location=location,
                error=f"{context}\n{reason}\n{type(exc).__name__} · {location}")
