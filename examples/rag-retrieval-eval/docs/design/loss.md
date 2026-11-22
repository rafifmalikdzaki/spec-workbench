# Loss

## loss-contrastive-margin

Score query-document dense pairs via an in-batch contrastive margin objective
over hard negatives drawn from adjacent topic clusters while keeping positive
concept similarity above threshold margin `0.25`.

Check `python3 src/eval_retrieval.py --check loss` verifies every positive
query-document pair scores strictly higher dense cosine similarity than the
closest hard negative in the same index.
