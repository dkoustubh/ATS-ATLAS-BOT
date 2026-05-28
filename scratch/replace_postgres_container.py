import paramiko
import time

def replace_container():
    host = "192.168.11.165"
    user = "ats"
    password = "1234"
    
    print(f"Connecting to GPU workstation {user}@{host}...")
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    try:
        ssh.connect(host, username=user, password=password, timeout=15)
        print("Connected successfully!")
        
        # 1. Stop existing container
        print("\n---> Stopping existing 'my-postgres' container...")
        stdin, stdout, stderr = ssh.exec_command("docker stop my-postgres")
        print("Stop STDOUT:", stdout.read().decode('utf-8').strip())
        print("Stop STDERR:", stderr.read().decode('utf-8').strip())
        
        # 2. Remove existing container
        print("\n---> Removing existing 'my-postgres' container...")
        stdin, stdout, stderr = ssh.exec_command("docker rm my-postgres")
        print("Remove STDOUT:", stdout.read().decode('utf-8').strip())
        print("Remove STDERR:", stderr.read().decode('utf-8').strip())
        
        # 3. Pull and run new container with pgvector/pgvector:pg16
        print("\n---> Starting new 'my-postgres' container with pgvector/pgvector:pg16...")
        docker_run_cmd = (
            "docker run -d "
            "--name my-postgres "
            "-p 5432:5432 "
            "-e POSTGRES_USER=admin "
            "-e POSTGRES_PASSWORD='Ats@123*' "
            "-v pgdata:/var/lib/postgresql/data "
            "--restart unless-stopped "
            "pgvector/pgvector:pg16"
        )
        print(f"Executing: {docker_run_cmd}")
        stdin, stdout, stderr = ssh.exec_command(docker_run_cmd)
        print("Run STDOUT:", stdout.read().decode('utf-8').strip())
        print("Run STDERR:", stderr.read().decode('utf-8').strip())
        
        # 4. Wait a few seconds and verify status
        print("\n---> Waiting 10 seconds for container to initialize...")
        time.sleep(10)
        
        stdin, stdout, stderr = ssh.exec_command("docker ps --filter name=my-postgres")
        print("Verification STDOUT:")
        print(stdout.read().decode('utf-8').strip())

    except Exception as e:
        print(f"Error: {e}")
    finally:
        ssh.close()

if __name__ == "__main__":
    replace_container()
