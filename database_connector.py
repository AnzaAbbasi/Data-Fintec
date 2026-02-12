import os
import yaml
from typing import Dict, List
import psycopg2
from psycopg2.extras import RealDictCursor
import logging

logger = logging.getLogger(__name__)

class DatabaseConnector:
    def __init__(self, env: str = 'local'):
        self.env = env
        self.connections = {}
        
    def get_local_docker_urls(self) -> Dict:
        """Get database URLs from environment variables"""
        # Use environment variables for connection URLs
        urls = {}
        
        # Control Plane Database (from postgres-cp service)
        control_plane_url = os.getenv('CONTROL_PLANE_DB_URL')
        if control_plane_url:
            urls['control_plane'] = control_plane_url
        else:
            # Fallback if environment variable is not set
            urls['control_plane'] = 'postgresql://admin:password@postgres-cp:5432/control_plane'
        
        # Global Database (from postgres-global service)
        global_url = os.getenv('GLOBAL_DB_URL')
        if global_url:
            urls['global'] = global_url
        else:
            urls['global'] = 'postgresql://admin:password@postgres-global:5432/global_db'
        
        # Data Plane Shared Database (from postgres-dp-shared)
        dp_shared_url = os.getenv('DP_SHARED_DB_URL')
        if dp_shared_url:
            urls['dp_shared'] = dp_shared_url
        else:
            urls['dp_shared'] = 'postgresql://admin:password@postgres-dp-shared:5432/dp_shared'
        
        # Data Plane Enterprise Database (from postgres-dp-enterprise-demo)
        dp_enterprise_url = os.getenv('DP_ENTERPRISE_DB_URL')
        if dp_enterprise_url:
            urls['dp_enterprise'] = dp_enterprise_url
        else:
            urls['dp_enterprise'] = 'postgresql://admin:password@postgres-dp-enterprise-demo:5432/dp_enterprise'
        
        logger.info(f"Database URLs configured for {self.env} environment")
        for name, url in urls.items():
            # Mask password in logs for security
            safe_url = url.replace(f":{os.getenv('POSTGRES_CP_PASSWORD', 'password')}@", ":****@")
            safe_url = safe_url.replace(f":{os.getenv('POSTGRES_GLOBAL_PASSWORD', 'password')}@", ":****@")
            safe_url = safe_url.replace(f":{os.getenv('POSTGRES_DP_SHARED_PASSWORD', 'password')}@", ":****@")
            safe_url = safe_url.replace(f":{os.getenv('POSTGRES_DP_ENTERPRISE_PASSWORD', 'password')}@", ":****@")
            logger.debug(f"  {name}: {safe_url}")
        
        return urls
    
    def get_connection(self, db_name: str):
        """Get or create database connection"""
        if db_name not in self.connections:
            urls = self.get_local_docker_urls()
            
            if db_name not in urls:
                raise ValueError(f"Database '{db_name}' not configured. Available databases: {list(urls.keys())}")
                
            url = urls[db_name]
            logger.info(f"Connecting to {db_name}")
            
            conn = psycopg2.connect(url, cursor_factory=RealDictCursor)
            self.connections[db_name] = conn
            
        return self.connections[db_name]
    
    def close_all(self):
        """Close all database connections"""
        for name, conn in self.connections.items():
            try:
                conn.close()
                logger.info(f"Closed connection to {name}")
            except Exception as e:
                logger.error(f"Error closing connection to {name}: {e}")
        self.connections.clear()