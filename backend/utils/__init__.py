# Utils package
from utils.redaction import install_record_redaction

# Cualquier proceso que use estas utilidades (app, scripts, MCP) redacta sus logs
install_record_redaction()
