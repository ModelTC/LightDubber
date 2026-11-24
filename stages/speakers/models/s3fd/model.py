"""Image preprocessing and checkpoint loading for S3FD face detection."""

import cv2
import numpy as np

from stages.speakers.utils import numpy_nms
from .network import S3FDNet


class S3FDFaceDetector:
    """Original S3FD float32 forward with reusable, exact-shape prior boxes.

    The backbone and head operations follow TalkNet-ASD's S3FDNet.forward.
    Priors are immutable and depend only on feature-map and input dimensions.
    """

    def __init__(self, checkpoint, device):
        import torch

        self.device = device
        self.net = S3FDNet().to(device)
        self.net.load_state_dict(torch.load(checkpoint, map_location=device, weights_only=True))
        self.net.eval()
        self.mean = np.array([104., 117., 123.], dtype=np.float32)[:, None, None]

    def detect_faces(self, image, conf_th=.8, scales=(1.,)):
        return self.detect_batch([image], conf_th, scales)[0]

    def detect_batch(self, images, conf_th=.8, scales=(1.,)):
        """Batch equal-size frames, retaining per-frame thresholds and NMS."""
        import torch

        height, width = images[0].shape[:2]
        boxes = [[] for _ in images]
        dimensions = torch.tensor([width, height, width, height])
        with torch.inference_mode():
            for scale in scales:
                pixels = []
                for image in images:
                    resized = cv2.resize(image, dsize=(0, 0), fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
                    values = resized.transpose(2, 0, 1)[[2, 1, 0]].astype(np.float32)
                    values -= self.mean
                    pixels.append(values[[2, 1, 0]])
                predictions = self.net(torch.from_numpy(np.stack(pixels)).to(self.device))
                for result, categories in zip(boxes, predictions):
                    for category in categories:
                        selected = category[category[:, 0] > conf_th]
                        points = (selected[:, 1:] * dimensions).cpu().numpy()
                        result.append(np.column_stack((points, selected[:, 0].cpu().numpy())).astype(np.float64))
        results = [np.concatenate(items, axis=0) for items in boxes]
        return [items[numpy_nms(items, .1)] for items in results]
