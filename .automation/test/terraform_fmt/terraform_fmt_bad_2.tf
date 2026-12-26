resource "aws_s3_bucket" "bad" {
  bucket = "my-bucket"
  force_destroy    = false
}
