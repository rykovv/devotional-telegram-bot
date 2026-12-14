from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, scoped_session

from configparser import ConfigParser

CONFIG_FILE_NAME = 'config.ini'

config = ConfigParser()
config.read(CONFIG_FILE_NAME)

engine = create_engine(f'postgresql://{config["database"]["user"]}:{config["database"]["password"]}@{config["database"]["address"]}:{config["database"]["port"]}/{config["database"]["name"]}')
session_factory = sessionmaker(bind=engine)
Session = scoped_session(session_factory)

Base = declarative_base()