class ProjectNotFoundError(Exception):
    def __init__(self, project_id: int):
        self.project_id = project_id
        super().__init__(f"Project {project_id} not found")

class ImageNotFoundError(Exception):
    def __init__(self, image_id: str):
        self.image_id = image_id
        super().__init__(f"Image {image_id} not found")