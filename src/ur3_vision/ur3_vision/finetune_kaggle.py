
# 1. Base Config
_base_ = ['configs/skeleton/posec3d/slowonly_r50_8xb16-u48-240e_ntu60-xsub-keypoint.py']

# 2. Dataset Paths
data_root = '/kaggle/input/hoi-dataset/' 
ann_file_train = 'hoi_posec3d_train_2d_finetune.pkl'
ann_file_val = 'hoi_posec3d_val_2d_finetune.pkl'
work_dir = '/kaggle/working/posec3d_final'

# 3. Skeleton Definition
custom_skeleton = [
    [0, 1], [0, 2], [1, 3], [2, 4], [0, 5], [0, 6], [5, 7], [7, 9], 
    [6, 8], [8, 10], [5, 11], [11, 13], [13, 15], [6, 12], [12, 14], [14, 16],
    [9, 17], [10, 17] 
]

model = dict(
    backbone=dict(in_channels=18),
    cls_head=dict(num_classes=7) 
)

dataset_type = 'PoseDataset'

# 4. PIPELINE CHUẨN (FIX LỖI 36 CHANNELS)
train_pipeline = [
    dict(type='UniformSampleFrames', clip_len=48, num_clips=1),
    dict(type='PoseDecode'),
    dict(type='PoseCompact', hw_ratio=1., allow_imgpad=True),
    dict(type='Resize', scale=(-1, 64)),
    dict(type='CenterCrop', crop_size=64),
    dict(
        type='GeneratePoseTarget', 
        sigma=0.6, 
        use_score=True, 
        with_kp=True, 
        
        # --- SỬA LỖI TẠI ĐÂY ---
        with_limb=False,  # Tắt vẽ đường nối (Limb)
        double=False,     # Tắt nhân đôi kênh (chỉ lấy 18 kênh khớp)
        # -----------------------
        
        skeletons=custom_skeleton,
        left_kp=[1, 3, 5, 7, 9, 11, 13, 15],
        right_kp=[2, 4, 6, 8, 10, 12, 14, 16],
    ),
    dict(type='FormatShape', input_format='NCTHW_Heatmap'),
    dict(type='PackActionInputs')
]

val_pipeline = [
    dict(type='UniformSampleFrames', clip_len=48, num_clips=1, test_mode=True),
    dict(type='PoseDecode'),
    dict(type='PoseCompact', hw_ratio=1., allow_imgpad=True),
    dict(type='Resize', scale=(-1, 64)),
    dict(type='CenterCrop', crop_size=64),
    dict(
        type='GeneratePoseTarget', 
        sigma=0.6, 
        use_score=True, 
        with_kp=True,
        
        # --- SỬA LỖI TẠI ĐÂY ---
        with_limb=False,
        double=False,
        # -----------------------
        
        skeletons=custom_skeleton,
        left_kp=[1, 3, 5, 7, 9, 11, 13, 15],
        right_kp=[2, 4, 6, 8, 10, 12, 14, 16],
    ),
    dict(type='FormatShape', input_format='NCTHW_Heatmap'),
    dict(type='PackActionInputs')
]

train_dataloader = dict(
    batch_size=16, 
    dataset=dict(
        _delete_=True, 
        type=dataset_type,
        ann_file=data_root + ann_file_train,
        data_prefix=dict(video=data_root),
        pipeline=train_pipeline
    )
)

val_dataloader = dict(
    dataset=dict(
        _delete_=True,
        type=dataset_type,
        ann_file=data_root + ann_file_val,
        data_prefix=dict(video=data_root),
        pipeline=val_pipeline
    )
)
test_dataloader = val_dataloader

load_from = 'https://download.openmmlab.com/mmaction/skeleton/posec3d/slowonly_r50_u48_240e_ntu60_xsub_keypoint/slowonly_r50_u48_240e_ntu60_xsub_keypoint-f3adabf1.pth'

optim_wrapper = dict(optimizer=dict(lr=0.005))
train_cfg = dict(max_epochs=25, val_interval=1)
