import paramiko

def check_pgvector():
    host = "192.168.11.165"
    user = "ats"
    password = "1234"
    
    print(f"Connecting to GPU workstation {user}@{host}...")
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    try:
        ssh.connect(host, username=user, password=password, timeout=15)
        print("Connected successfully!")
        
        # Test creating the database and the extension inside docker
        print("\n---> Checking if database 'atlas_rfq' can be created and 'vector' extension is available...")
        # Since it's docker postgres, we can use docker exec
        create_db_cmd = 'docker exec -u postgres my-postgres psql -U admin -d postgres -c "CREATE DATABASE atlas_rfq;"'
        stdin, stdout, stderr = ssh.exec_command(create_db_cmd)
        print("Create DB STDOUT:", stdout.read().decode('utf-8').strip())
        print("Create DB STDERR:", stderr.read().decode('utf-8').strip())
        
        test_vector_cmd = 'docker exec -u postgres my-postgres psql -U admin -d atlas_rfq -c "CREATE EXTENSION IF NOT EXISTS vector;"'
        stdin, stdout, stderr = ssh.exec_command(test_vector_cmd)
        out = stdout.read().decode('utf-8').strip()
        err = stderr.read().decode('utf-8').strip()
        print("Create Extension STDOUT:", out)
        print("Create Extension STDERR:", err)

    except Exception as e:
        print(f"Error: {e}")
    finally:
        ssh.close()

if __name__ == "__main__":
    check_pgvector()
