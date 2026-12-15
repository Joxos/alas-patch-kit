# ALAS toolkit site customization (runs at interpreter startup, before numpy import).
# 1) ALAS's installer may run pip inside this toolkit; drop the global
#    PIP_REQUIRE_VIRTUALENV guard for this interpreter only.
import os
os.environ.pop("PIP_REQUIRE_VIRTUALENV", None)

# 2) Cap BLAS/OpenMP thread pools before numpy/scipy import.
#    OpenBLAS allocates per-thread buffers for every logical core; on many-core
#    machines that can add hundreds of MB per process and a burst of threads.
#    Two threads is plenty for ALAS's small arrays and keeps the footprint low.
for _k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_k, "2")
