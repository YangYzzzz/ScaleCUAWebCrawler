import os
import shutil
import tempfile
import time
import traceback
from loguru import logger


class ChromeProfileManager:
    def __init__(self, base_user_data_dir, worker_id=None):
        """
        Chrome Profile Manager for handling user data directories in single or multi-process environments.

        Args:
            base_user_data_dir: Base directory for Chrome user data
            worker_id: Worker process ID (for multi-process environments)
        """
        self.base_user_data_dir = base_user_data_dir
        self.worker_id = worker_id

        # Create independent profile for multi-process environments
        if worker_id is not None:
            # Worker-specific user data directory
            self.worker_user_data_dir = f"{base_user_data_dir}_worker_{worker_id}"
        else:
            # Single process mode uses original user data directory
            self.worker_user_data_dir = base_user_data_dir

        self.src_profile_dir = base_user_data_dir
        self.dst_profile_dir = self.worker_user_data_dir

    def setup_worker_profile(self):
        """
        Set up a dedicated profile copy for the worker process.

        In multi-process mode, copies from base profile to worker profile.
        In single process mode, uses the original profile directly.

        Returns:
            str: Path to the worker's profile directory
        """
        if self.worker_id is None:
            # Single process mode - use original profile
            logger.info(f"Single process mode: using original profile at {self.worker_user_data_dir}")
            return self.worker_user_data_dir

        # Multi-process mode - create a profile copy
        try:
            logger.info(f"Creating dedicated profile for worker {self.worker_id} at {self.worker_user_data_dir}")

            # Remove destination directory if it already exists
            if os.path.exists(self.dst_profile_dir):
                shutil.rmtree(self.dst_profile_dir)

            # Copy the entire profile directory
            shutil.copytree(self.src_profile_dir, self.dst_profile_dir)
            logger.info(f"Profile copy completed for worker {self.worker_id}")

            return self.worker_user_data_dir

        except Exception as e:
            logger.error(f"Error creating worker profile: {str(e)}")
            logger.error(traceback.format_exc())
            return None