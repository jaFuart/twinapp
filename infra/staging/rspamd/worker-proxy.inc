bind_socket = "0.0.0.0:11332";
count = 1;
milter = yes;
upstream "local" {
  default = yes;
  self_scan = yes;
}
