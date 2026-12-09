"""Import every model so SQLAlchemy metadata (and Alembic autogenerate) sees the full schema."""

from app.modules.actions.models import *  # noqa: F403
from app.modules.admin.models import *  # noqa: F403
from app.modules.ai.models import *  # noqa: F403
from app.modules.alerts.models import *  # noqa: F403
from app.modules.audit.models import *  # noqa: F403
from app.modules.auth.models import *  # noqa: F403
from app.modules.correlation.models import *  # noqa: F403
from app.modules.deployments.models import *  # noqa: F403
from app.modules.evaluation.models import *  # noqa: F403
from app.modules.incidents.models import *  # noqa: F403
from app.modules.notifications.models import *  # noqa: F403
from app.modules.orgs.models import *  # noqa: F403
from app.modules.postmortems.models import *  # noqa: F403
from app.modules.runbooks.models import *  # noqa: F403
from app.modules.services.models import *  # noqa: F403
