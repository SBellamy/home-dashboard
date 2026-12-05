import os
import uvicorn
from .main import app

uvicorn.run(app, host=os.environ.get('DASHBOARD_HOST', '127.0.0.1'),
            port=int(os.environ.get('DASHBOARD_PORT', '8090')))
