"""
Application configuration
Reads from environment variables with sensible defaults
"""
import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    """Base configuration"""
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-secret-key-change-in-production'
    FLASK_ENV = os.environ.get('FLASK_ENV', 'development')
    DEBUG = FLASK_ENV == 'development'
    
    # Database
    DATABASE_PATH = os.environ.get('DATABASE_PATH', 'palladium.db')
    
    # Pipeline scheduling
    PIPELINE_INTERVAL_HOURS = int(os.environ.get('PIPELINE_INTERVAL_HOURS', 6))
    
    # Model settings
    EMBEDDING_MODEL = 'all-MiniLM-L6-v2'
    SPACY_MODEL = 'en_core_web_sm'
    
    # Clustering parameters
    CLUSTER_DISTANCE_THRESHOLD = 0.40
    MIN_ARTICLES_PER_CLUSTER = 2
    MIN_PUBLISHERS_PER_CLUSTER = 2
    
    # Coverage analysis
    COMMON_ENTITY_THRESHOLD = 0.80  # 80% of publishers must mention
    TOP_KEYWORDS_PER_PUBLISHER = 5
