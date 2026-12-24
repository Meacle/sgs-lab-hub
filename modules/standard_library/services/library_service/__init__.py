"""标准库服务：按职责拆分的包（common / documents / search / ask / compare / notes / versions / snapshot）。

对外保持与参考实现 `library_service` 相同的扁平命名空间。
"""
from modules.standard_library.services.library_service.common import *  # noqa: F401,F403
from modules.standard_library.services.library_service.common import _remember  # noqa: F401
from modules.standard_library.services.library_service.documents import *  # noqa: F401,F403
from modules.standard_library.services.library_service.documents import (  # noqa: F401
    _doc_dict, _insert_fts, _recompute_latest, _delete_fts_for_doc, _sample_text_from_clauses,
)
from modules.standard_library.services.library_service.search import *  # noqa: F401,F403
from modules.standard_library.services.library_service.search import _hit, _citation, _snippet  # noqa: F401
from modules.standard_library.services.library_service.ask import *  # noqa: F401,F403
from modules.standard_library.services.library_service.ask import _known_codes, _latest_doc_id  # noqa: F401
from modules.standard_library.services.library_service.compare import *  # noqa: F401,F403
from modules.standard_library.services.library_service.notes import *  # noqa: F401,F403
from modules.standard_library.services.library_service.versions import *  # noqa: F401,F403
from modules.standard_library.services.library_service.snapshot import *  # noqa: F401,F403
