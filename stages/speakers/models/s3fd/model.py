"""Image preprocessing and checkpoint loading for S3FD face detection."""

import os

import cv2
import numpy as np

from stages.speakers.utils import numpy_nms
from .network import S3FDNet


def use_fp16(device):
    return str(device).startswith("cuda") and os.getenv("LIGHTDUBBER_S3FD_FP16") == "1"


class S3FDFaceDetector:
    """S3FD forward with reusable, exact-shape prior boxes.

    The backbone and head operations follow TalkNet-ASD's S3FDNet.forward.
    Priors are immutable and depend only on feature-map and input dimensions.
    """

    def __init__(self, checkpoint, device):
        import torch

        self.device = device
        self.net = S3FDNet().to(device)
        self.net.load_state_dict(torch.load(checkpoint, map_location=device, weights_only=True))
        self.dtype = torch.float32
        if use_fp16(device):
            self.dtype = torch.float16
            self.net.to(memory_format=torch.channels_last)
            for module in self.net.modules():
                if isinstance(module, torch.nn.Conv2d):
                    module.half()
        self.net.eval()
        self.mean = torch.tensor([123, 117, 104], device=device, dtype=self.dtype)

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
                resized = images if scale == 1 else [
                    cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR) for image in images]
                rgb = torch.from_numpy(np.stack(resized)).to(self.device)
                predictions = self.net((rgb - self.mean).permute(0, 3, 1, 2))
                for result, categories in zip(boxes, predictions):
                    for category in categories:
                        selected = category[category[:, 0] > conf_th]
                        points = (selected[:, 1:] * dimensions).cpu().numpy()
                        result.append(np.column_stack((points, selected[:, 0].cpu().numpy())).astype(np.float64))
        results = [np.concatenate(items, axis=0) for items in boxes]
        return [items[numpy_nms(items, .1)] for items in results]
