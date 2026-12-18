"""Independent benchmark: natural ophthalmology conversations -> clinical documentation (synthetic, offline).

Versions are recorded in every run file. Bump:
- DATASET_VERSION when any conversation changes,
- REFERENCE_VERSION when any reference answer changes,
- SCORING_VERSION when any scoring rule, vocabulary alias or effort weight changes (docs/SCORING.md).
"""
DATASET_VERSION = "1.0.0"
REFERENCE_VERSION = "1.0.0"
SCORING_VERSION = "1.1.0"   # 1.0.0 -> 1.1.0: loophole fixes, docs/SCORING.md "Changes"
PREDICTION_SCHEMA = "1.0"

# Pins (docs/INTEGRITY.md, ambient_eval/integrity.py). Every run refuses to start if one of these does not match.
MANIFEST_SHA256 = "1a4ef5aca1f9a7a029a79d997db31b27580c43e445e91f92797d23180c4e97a6"
BACKEND_MANIFEST_SHA256 = "712e0e5ea768a0412718d8ac0c10f57b35ec90c90a6630be610535db1df17847"
SCORING_SOURCES_SHA256 = "c219308c5221a2c2a756adbcb531f03c9e642b3179a199025088c19a9dc125c3"
