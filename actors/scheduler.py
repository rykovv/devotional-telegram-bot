import threading
import time
import functools
import traceback

from configparser import ConfigParser

import schedule
import utils.consts as consts
from utils.utils import get_logger

config = ConfigParser()
config.read(consts.CONFIG_FILE_NAME)

cease_continuous_run = threading.Event()
is_test = config['deployment']['build'] == 'test'


def catch_exceptions_decorator(job_func):
    @functools.wraps(job_func)
    def wrapper(*args, **kwargs):
        try:
            return job_func(*args, **kwargs)
        except Exception as e:
            logger = get_logger()
            tb = ''.join(traceback.format_exception(None, e, e.__traceback__))
            logger.error(f'Entered exception handler for one of the threads with following traceback:\n{tb}')
    return wrapper


def _register_task(task):
    """Register a single task descriptor with the schedule library.

    Task descriptor keys:
        fn:               callable to run
        interval_hours:   run every N hours (optional)
        at:               minute mark for hourly tasks, e.g. ':00' (optional)
        interval_minutes: run every N minutes (optional)
        interval_seconds: run every N seconds (optional)
        test_seconds:     override interval in test deployment (optional)
    """
    fn = task['fn']

    if is_test and 'test_seconds' in task:
        schedule.every(task['test_seconds']).seconds.do(fn)
        return

    if 'interval_hours' in task:
        job = schedule.every(task['interval_hours']).hours
        if 'at' in task:
            job.at(task['at'])
        job.do(fn)
    elif 'interval_minutes' in task:
        schedule.every(task['interval_minutes']).minutes.do(fn)
    elif 'interval_seconds' in task:
        schedule.every(task['interval_seconds']).seconds.do(fn)


def _run_continuously(interval=1):
    """Continuously run, while executing pending jobs at each
    elapsed time interval.

    Please note that it is *intended behavior that this does not
    run missed jobs*. For example, if you've registered a job that
    should run every minute and you set a continuous run interval
    of one hour then your job won't be run 60 times at each
    interval but only once.
    """

    class ScheduleThread(threading.Thread):
        @classmethod
        def run(cls):
            while not cease_continuous_run.is_set():
                schedule.run_pending()
                time.sleep(interval)

    continuous_thread = ScheduleThread()
    continuous_thread.start()


def run(tasks: list, interval=1):
    """Start the background scheduler with the given task descriptors."""
    for task in tasks:
        _register_task(task)

    _run_continuously(interval)


def stop():
    """Stop the background scheduler thread."""
    cease_continuous_run.set()
